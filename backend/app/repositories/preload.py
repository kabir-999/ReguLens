"""Batch-load rows into the session so later ``db.get`` calls are identity-map hits, not queries.

Use before a loop that looks up a related row per item: one ``IN (...)`` query replaces N lookups.
"""

from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session


def preload(db: Session, model, ids: Iterable) -> None:
    wanted = {i for i in ids if i is not None}
    if wanted:
        db.scalars(select(model).where(model.id.in_(wanted))).all()
