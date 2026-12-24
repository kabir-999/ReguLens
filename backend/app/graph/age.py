"""Apache AGE client.

Safety rules:
* Only fixed, server-defined Cypher templates are executed; users never submit Cypher.
* All values are passed as AGE parameters (third argument of cypher(), bound server-side
  by psycopg as a prepared-statement parameter) — never interpolated into query text.
* Labels / relationship types cannot be parameterised in Cypher, so they are validated
  against a closed whitelist before being placed in the template.
* The graph name comes from configuration and is validated as an identifier.
"""

from __future__ import annotations

import json
import re
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import get_logger

log = get_logger("graph")

NODE_LABELS = frozenset({
    "RegulatoryAuthority", "Regulation", "Circular", "MasterDirection", "Section", "Clause", "Obligation",
    "RegulatedEntity", "BusinessFunction", "Deadline", "Amendment", "RegulatoryTopic",
})
EDGE_TYPES = frozenset({
    "ISSUED_BY", "CONTAINS", "HAS_CLAUSE", "DEFINES", "APPLIES_TO", "AMENDS", "SUPERSEDES", "REFERENCES",
    "RELATED_TO", "HAS_DEADLINE", "AFFECTS", "REQUIRES_ACTION",
})
_PROP = re.compile(r"^[a-z_][a-z0-9_]{0,40}$")
_IDENT = re.compile(r"^[a-z_][a-z0-9_]{2,62}$")
_COLUMN = re.compile(r"^[a-z][a-z0-9_]{0,30}$")
_AGTYPE_SUFFIX = re.compile(r"::(vertex|edge|path|numeric|agtype)\s*$")


class GraphUnavailableError(RuntimeError):
    pass


def _graph_name() -> str:
    name = get_settings().age_graph_name
    if not _IDENT.match(name):
        raise ValueError("Invalid AGE graph name")
    return name


def _label(label: str) -> str:
    if label not in NODE_LABELS:
        raise ValueError(f"Label not allowed: {label}")
    return label


def _edge(edge: str) -> str:
    if edge not in EDGE_TYPES:
        raise ValueError(f"Relationship type not allowed: {edge}")
    return edge


def parse_agtype(value: Any) -> Any:
    if value is None:
        return None
    s = str(value)
    s = _AGTYPE_SUFFIX.sub("", s)
    # vertices/edges nested inside lists also carry suffixes
    s = re.sub(r"\}::(vertex|edge)", "}", s)
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        return s


class AGEGraph:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.graph = _graph_name()

    def _cursor(self):
        if not get_settings().graph_enabled:
            raise GraphUnavailableError("Graph is disabled by configuration")
        conn = self.db.connection().connection.driver_connection
        return conn.cursor()

    def run(self, cypher: str, params: dict | None = None, columns: tuple[str, ...] = ("r",)) -> list[tuple]:
        """Execute a server-defined Cypher template with bound parameters."""
        if "$$" in cypher:
            raise ValueError("Template must not contain dollar quoting")
        if not all(_COLUMN.match(c) for c in columns):
            raise ValueError("Invalid result column name")
        cols = ", ".join(f"{c} ag_catalog.agtype" for c in columns)
        # Safe composition: the graph name and column aliases are validated identifiers, the Cypher text is a
        # server-defined template (never user input, labels whitelisted), and all values are bound via %s.
        sql = (f"SELECT * FROM ag_catalog.cypher('{self.graph}', $$ {cypher} $$, %s) AS ({cols})"  # noqa: S608  # nosec B608
               if params is not None else
               f"SELECT * FROM ag_catalog.cypher('{self.graph}', $$ {cypher} $$) AS ({cols})")  # noqa: S608  # nosec B608
        try:
            cur = self._cursor()
            cur.execute(sql, (json.dumps(params, default=str),) if params is not None else None)
            rows = cur.fetchall() if cur.description else []
            cur.close()
        except GraphUnavailableError:
            raise
        except Exception as exc:
            msg = str(exc).splitlines()[0][:300]
            if "does not exist" in msg and ("cypher" in msg or "ag_catalog" in msg or "graph" in msg):
                raise GraphUnavailableError(msg) from exc
            raise
        return [tuple(parse_agtype(v) for v in row) for row in rows]

    # ---- administration -------------------------------------------------
    def ensure_graph(self) -> None:
        cur = self._cursor()
        try:
            cur.execute("SELECT count(*) FROM ag_catalog.ag_graph WHERE name = %s", (self.graph,))
            if cur.fetchone()[0] == 0:
                cur.execute("SELECT ag_catalog.create_graph(%s)", (self.graph,))
            for label in sorted(NODE_LABELS):
                cur.execute("SELECT count(*) FROM ag_catalog.ag_label l JOIN ag_catalog.ag_graph g "
                            "ON l.graph = g.graphid WHERE g.name = %s AND l.name = %s", (self.graph, label))
                if cur.fetchone()[0] == 0:
                    cur.execute("SELECT ag_catalog.create_vlabel(%s, %s)", (self.graph, label))
            for edge in sorted(EDGE_TYPES):
                cur.execute("SELECT count(*) FROM ag_catalog.ag_label l JOIN ag_catalog.ag_graph g "
                            "ON l.graph = g.graphid WHERE g.name = %s AND l.name = %s", (self.graph, edge))
                if cur.fetchone()[0] == 0:
                    cur.execute("SELECT ag_catalog.create_elabel(%s, %s)", (self.graph, edge))
        finally:
            cur.close()

    def available(self) -> bool:
        try:
            cur = self._cursor()
            cur.execute("SELECT count(*) FROM ag_catalog.ag_graph WHERE name = %s", (self.graph,))
            ok = cur.fetchone()[0] == 1
            cur.close()
            return ok
        except Exception:
            return False

    # ---- writes (idempotent MERGE on stable uid) -------------------------
    @staticmethod
    def _set_clause(var: str, props: dict) -> tuple[str, dict]:
        clean = {k: v for k, v in props.items() if v is not None}
        for k in clean:
            if not _PROP.match(k):
                raise ValueError(f"Invalid property name: {k}")
        clause = ", ".join(f"{var}.{k} = $p_{k}" for k in clean)
        return (f" SET {clause}" if clause else ""), {f"p_{k}": v for k, v in clean.items()}

    def merge_node(self, label: str, uid: str, props: dict) -> None:
        lbl = _label(label)
        set_clause, params = self._set_clause("n", props)
        self.run(f"MERGE (n:{lbl} {{uid: $uid}}){set_clause} RETURN n.uid", {"uid": uid, **params})

    def merge_edge(self, src_label: str, src_uid: str, edge: str, dst_label: str, dst_uid: str,
                   props: dict | None = None) -> None:
        s, e, d = _label(src_label), _edge(edge), _label(dst_label)
        set_clause, params = self._set_clause("r", props or {})
        self.run(
            f"MATCH (a:{s} {{uid: $src}}), (b:{d} {{uid: $dst}}) MERGE (a)-[r:{e}]->(b){set_clause} RETURN id(r)",
            {"src": src_uid, "dst": dst_uid, **params},
        )

    def delete_outgoing(self, label: str, uid: str, edge: str) -> None:
        lbl, e = _label(label), _edge(edge)
        self.run(f"MATCH (a:{lbl} {{uid: $uid}})-[r:{e}]->() DELETE r RETURN 1", {"uid": uid})

    def delete_node(self, label: str, uid: str) -> None:
        lbl = _label(label)
        self.run(f"MATCH (a:{lbl} {{uid: $uid}}) DETACH DELETE a RETURN 1", {"uid": uid})

    # ---- reads (tenant filtered) ------------------------------------------
    def neighbours(self, label: str, uid: str, orgs: list[str], limit: int = 150) -> list[tuple]:
        lbl = _label(label)
        return self.run(
            f"MATCH (a:{lbl} {{uid: $uid}})-[r]-(b) WHERE b.org IN $orgs "
            f"RETURN a, r, b LIMIT {int(limit)}",
            {"uid": uid, "orgs": orgs}, columns=("a", "r", "b"),
        )

    def neighbours_any(self, uid: str, orgs: list[str], limit: int = 150) -> list[tuple]:
        return self.run(
            f"MATCH (a {{uid: $uid}})-[r]-(b) WHERE b.org IN $orgs RETURN a, r, b LIMIT {int(limit)}",
            {"uid": uid, "orgs": orgs}, columns=("a", "r", "b"),
        )

    def doc_relations(self, uids: list[str], orgs: list[str], types: list[str]) -> list[tuple]:
        for t in types:
            _edge(t)
        return self.run(
            "MATCH (a)-[r]-(b) WHERE a.uid IN $uids AND label(r) IN $types AND b.org IN $orgs RETURN a, r, b",
            {"uids": uids, "types": types, "orgs": orgs}, columns=("a", "r", "b"),
        )

    def label_counts(self) -> dict[str, int]:
        rows = self.run("MATCH (n) RETURN label(n), count(*)", None, columns=("l", "c"))
        return {str(r[0]): int(r[1]) for r in rows}

    def edge_counts(self) -> dict[str, int]:
        rows = self.run("MATCH ()-[r]->() RETURN label(r), count(*)", None, columns=("l", "c"))
        return {str(r[0]): int(r[1]) for r in rows}
