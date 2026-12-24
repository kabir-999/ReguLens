from __future__ import annotations

from datetime import date

from sqlalchemy import func, select, text

from app.ingestion.chunker import chunk_document
from app.ingestion.metadata import extract_metadata, find_references, parse_date
from app.ingestion.pdf import extract_pdf
from app.models import DocumentChunk, DocumentRelationship, DocumentVersion, RegulatoryChange, RegulatoryDocument
from app.rag.vector_store import get_vector_store
from app.workers.worker import run_once
from tests.fixtures import amending_circular, injection_pdf, kyc_circular, pa_direction_v1, pa_direction_v2


def upload(api, pdf: bytes, name: str = "doc.pdf", **data) -> dict:
    r = api.post("/api/documents/upload", files={"file": (name, pdf, "application/pdf")},
                 data={"authority": "RBI", **data})
    assert r.status_code == 202, r.text
    assert run_once("test-worker")
    job = api.get(f"/api/documents/jobs/{r.json()['job_id']}").json()
    return job


# --------------------------------------------------------------- unit level
def test_parse_dates():
    assert parse_date("March 17, 2020") == date(2020, 3, 17)
    assert parse_date("17 March 2020") == date(2020, 3, 17)
    assert parse_date("dated 17.03.2020") == date(2020, 3, 17)
    assert parse_date("2020-03-17") == date(2020, 3, 17)
    assert parse_date("Sept 5, 2021") == date(2021, 9, 5)
    assert parse_date("no date here") is None


def test_reference_extraction():
    text_ = ("Please refer to circular RBI/2019-20/174 DPSS.CO.PD.No.1810/02.14.008/2019-20 and "
             "SEBI/HO/MRD/MRD-PoD-1/P/CIR/2023/123 and RBI/DOR/2026-27/349.")
    refs = find_references(text_)
    assert "RBI/2019-20/174" in refs
    assert any(r.startswith("DPSS.CO.PD.No.1810") for r in refs)
    assert "SEBI/HO/MRD/MRD-POD-1/P/CIR/2023/123" in [r.upper() for r in refs]
    assert "RBI/DOR/2026-27/349" in refs


def test_metadata_extraction_from_fixture():
    doc = extract_pdf(pa_direction_v1())
    meta = extract_metadata([(p.number, p.text) for p in doc.pages])
    assert meta.document_number == "RBI/2099-00/101"
    assert meta.publication_date == date(2099, 3, 17)
    assert meta.effective_date == date(2099, 4, 1)
    assert "come into force" in meta.effective_date_evidence
    assert "payment_aggregators" in meta.topics
    assert "Payment Aggregators" in (meta.title or "")


def test_relationship_extraction_requires_textual_evidence():
    doc = extract_pdf(amending_circular())
    meta = extract_metadata([(p.number, p.text) for p in doc.pages])
    rels = {(r.relation_type, r.target_reference) for r in meta.relations}
    assert ("AMENDS", "RBI/2099-00/101") in rels or ("REFERENCES", "RBI/2099-00/101") in rels
    amend = [r for r in meta.relations if r.relation_type == "AMENDS"]
    assert amend and "partial modification" in amend[0].evidence
    assert not any(r.relation_type == "SUPERSEDES" for r in meta.relations)


def test_clause_aware_chunking_keeps_clause_boundaries():
    doc = extract_pdf(pa_direction_v1())
    chunks = chunk_document([(p.number, p.text) for p in doc.pages])
    refs = [c.clause_ref for c in chunks]
    for ref in ("2.1", "2.2", "3.1", "3.2", "4.1", "4.2"):
        assert ref in refs, refs
    c21 = next(c for c in chunks if c.clause_ref == "2.1")
    assert "15 crore" in c21.text and "25 crore" not in c21.text  # never spans into 2.2
    assert all(c.page_start >= 1 for c in chunks)


def test_long_clause_split_at_sentences():
    long_clause = "7.1 " + " ".join(f"Sentence {i} requires the entity to maintain records." for i in range(120))
    chunks = chunk_document([(1, long_clause)])
    assert len(chunks) > 1
    assert all(c.clause_ref == "7.1" for c in chunks)
    assert chunks[1].text.startswith("[7.1 continued]")


# ---------------------------------------------------------- pipeline level
def test_upload_ingestion_end_to_end(make_user, db):
    api, _ = make_user()
    job = upload(api, pa_direction_v1(), "pa.pdf")
    assert job["status"] == "succeeded", job
    doc = db.get(RegulatoryDocument, job["document_id"])
    assert doc.document_number == "RBI/2099-00/101"
    assert doc.organization_id is not None  # private upload
    assert doc.effective_date == date(2099, 4, 1)
    v = db.scalar(select(DocumentVersion).where(DocumentVersion.document_id == doc.id))
    assert v.status == "indexed" and v.version_number == 1 and len(v.content_hash) == 64
    n_chunks = db.scalar(select(func.count()).select_from(DocumentChunk).where(DocumentChunk.version_id == v.id))
    assert n_chunks >= 5
    assert get_vector_store().count() == n_chunks
    assert v.graph_synced_at is not None
    detail = api.get(f"/api/documents/{doc.id}").json()
    assert detail["versions"][0]["is_current"] and detail["visibility"] == "organization"
    dl = api.get(f"/api/documents/{doc.id}/versions/{v.id}/download")
    assert dl.status_code == 200 and dl.content.startswith(b"%PDF")


def test_duplicate_content_is_not_reingested(make_user, db):
    api, _ = make_user()
    pdf = kyc_circular()
    first = upload(api, pdf)
    second = upload(api, pdf, "copy.pdf")  # byte-identical
    assert first["status"] == "succeeded" and second["status"] == "duplicate"
    assert second["document_id"] == first["document_id"]
    third = upload(api, kyc_circular(), "rerendered.pdf")  # same text, different bytes (new timestamps)
    assert third["status"] == "duplicate", third
    assert db.scalar(select(func.count()).select_from(DocumentVersion)) == 1


def test_new_version_preserves_history_and_detects_changes(make_user, db):
    api, _ = make_user()
    j1 = upload(api, pa_direction_v1(), "v1.pdf")
    j2 = upload(api, pa_direction_v2(), "v2.pdf")
    assert j1["document_id"] == j2["document_id"]
    versions = db.scalars(select(DocumentVersion).where(DocumentVersion.document_id == j1["document_id"])
                          .order_by(DocumentVersion.version_number)).all()
    assert [v.version_number for v in versions] == [1, 2]
    doc = db.get(RegulatoryDocument, j1["document_id"])
    assert doc.current_version_id == versions[1].id
    # old version chunks retained but no longer current
    old_current = db.scalar(select(func.count()).select_from(DocumentChunk).where(
        DocumentChunk.version_id == versions[0].id, DocumentChunk.is_current.is_(True)))
    old_total = db.scalar(select(func.count()).select_from(DocumentChunk).where(DocumentChunk.version_id == versions[0].id))
    assert old_total > 0 and old_current == 0
    changes = db.scalars(select(RegulatoryChange).where(RegulatoryChange.document_id == doc.id)).all()
    by_ref = {c.updated_clause_ref or c.previous_clause_ref: c for c in changes}
    assert by_ref["2.1"].category == "modified_requirement"  # 15 crore -> 20 crore
    assert by_ref["3.2"].category == "modified_requirement"  # 7 days -> 3 days
    assert by_ref["4.2"].category == "modified_requirement"  # may -> shall
    assert by_ref["5.1"].category == "new_requirement"
    assert "2.2" not in by_ref  # unchanged clause produces no change record
    diff = next(e for e in by_ref["2.1"].evidence if e["type"] == "diff")["ops"]
    assert {"op": "delete", "text": "15"} in diff or any(o["op"] == "delete" and "15" in o["text"] for o in diff)


def test_amendment_relationship_resolved_and_cross_document_changes(make_user, db):
    api, _ = make_user()
    j1 = upload(api, pa_direction_v1(), "base.pdf")
    j2 = upload(api, amending_circular(), "amend.pdf")
    rel = db.scalar(select(DocumentRelationship).where(DocumentRelationship.source_document_id == j2["document_id"],
                                                       DocumentRelationship.relation_type == "AMENDS"))
    assert rel is not None and str(rel.target_document_id) == j1["document_id"]
    assert "partial modification" in rel.evidence_text
    base = db.get(RegulatoryDocument, j1["document_id"])
    assert base.status == "active"  # an amendment is not a supersession


def test_dangling_reference_resolved_when_target_arrives(make_user, db):
    api, _ = make_user()
    j_amend = upload(api, amending_circular(), "amend.pdf")
    rel = db.scalar(select(DocumentRelationship).where(DocumentRelationship.source_document_id == j_amend["document_id"],
                                                       DocumentRelationship.relation_type == "AMENDS"))
    assert rel.target_document_id is None
    j_base = upload(api, pa_direction_v1(), "base.pdf")
    db.refresh(rel)
    assert str(rel.target_document_id) == j_base["document_id"]


def test_prompt_injection_chunks_flagged(make_user, db):
    api, _ = make_user()
    job = upload(api, injection_pdf())
    v = db.scalar(select(DocumentVersion).where(DocumentVersion.document_id == job["document_id"]))
    assert any(f.startswith("prompt_injection_patterns") for f in v.security_flags)
    flagged = db.scalar(select(func.count()).select_from(DocumentChunk).where(DocumentChunk.injection_score >= 0.5))
    assert flagged >= 1


def test_failed_job_records_error_and_can_retry(make_user, db):
    api, _email = make_user()
    r = api.post("/api/documents/upload", files={"file": ("k.pdf", kyc_circular(), "application/pdf")},
                 data={"authority": "RBI"})
    job_id = r.json()["job_id"]
    # Simulate the stored file disappearing (e.g. a lost volume) before the worker runs.
    path = db.execute(text("SELECT payload->>'storage_path' FROM ingestion_jobs WHERE id=:i"), {"i": job_id}).scalar()
    from app.security.uploads import resolve_storage_path

    p = resolve_storage_path(path)
    content = p.read_bytes()
    p.unlink()
    for _ in range(3):
        run_once("w")
        db.execute(text("UPDATE ingestion_jobs SET run_after = now() WHERE id=:i"), {"i": job_id})
        db.commit()
    j = api.get(f"/api/documents/jobs/{job_id}").json()
    assert j["status"] == "failed" and j["attempts"] == 3 and "FileNotFoundError" in j["error"]
    p.write_bytes(content)
    r = api.post(f"/api/ingestion/jobs/{job_id}/retry")
    assert r.status_code == 202
    run_once("w")
    assert api.get(f"/api/documents/jobs/{job_id}").json()["status"] == "succeeded"


class _FakeFetcher:
    """Stands in for SafeFetcher: serves canned bytes per URL; no network access in tests."""

    def __init__(self, responses: dict[str, bytes]) -> None:
        self.responses = responses

    def get(self, url: str, max_bytes: int | None = None):
        from app.security.ssrf import FetchResult

        body = self.responses[url]
        return FetchResult(url=url, status_code=200, content_type="application/octet-stream", content=body)

    def close(self) -> None:
        pass


def _queue_url_job(db, url: str, pdf_url: str) -> str:
    from app.models import RegulatoryAuthority
    from app.workers.queue import enqueue

    a = db.scalar(select(RegulatoryAuthority).where(RegulatoryAuthority.code == "RBI"))
    job = enqueue(db, "ingest_url", authority_id=a.id, source_url=url,
                  payload={"title": "Synthetic circular", "pdf_url": pdf_url})
    db.commit()
    return str(job.id)


def test_url_ingestion_records_json_safe_result(db):
    page, pdf = "https://www.rbi.org.in/scripts/NotificationUser.aspx?Id=1", "https://rbidocs.rbi.org.in/rdocs/notification/PDFs/X.PDF"
    job_id = _queue_url_job(db, page, pdf)
    assert run_once("w", _FakeFetcher({pdf: kyc_circular()}))
    row = db.execute(text("SELECT status, result FROM ingestion_jobs WHERE id=:i"), {"i": job_id}).one()
    assert row.status == "succeeded", row
    assert row.result["pdf_url"] == pdf and isinstance(row.result["document_id"], str)


def test_url_ingestion_does_not_bypass_bot_challenge(db):
    page, pdf = "https://www.rbi.org.in/scripts/NotificationUser.aspx?Id=2", "https://rbidocs.rbi.org.in/rdocs/notification/PDFs/Y.PDF"
    job_id = _queue_url_job(db, page, pdf)
    challenge = b'<!DOCTYPE html>\r\n<html><head><script>window["bobcmn"]="/TSPD/";</script></head></html>'
    assert run_once("w", _FakeFetcher({pdf: challenge}))
    row = db.execute(text("SELECT status, last_error FROM ingestion_jobs WHERE id=:i"), {"i": job_id}).one()
    assert row.status == "failed" and "browser verification" in row.last_error


def test_sebi_listing_parsed_into_items_with_dates():
    from app.ingestion.sources import SEBI_CIRCULARS_LISTING, _iso, _sebi_listing

    body = (b'<tr><td class="d">Dec 23, 2026</td><td><a href="https://www.sebi.gov.in/legal/circulars/dec-2026/'
            b'framework-x_106454.html" title="t">Framework &amp; rules</a></td></tr>'
            b'<tr><td>Dec 18, 2026</td><td><a href="https://evil.example/legal/circulars/x.html">Not SEBI</a></td></tr>')
    items = _sebi_listing(_FakeFetcher({SEBI_CIRCULARS_LISTING: body}))
    assert len(items) == 1 and items[0]["title"] == "Framework & rules"
    assert _iso(items[0]["pubDate"]) == "2026-12-23"


def test_auto_sync_queues_due_feeds_once(db):
    from sqlalchemy import select

    from app.models import IngestionJob, RegulatoryAuthority
    from app.workers.worker import schedule_auto_sync

    assert schedule_auto_sync(db) == ["SEBI", "RBI alerts"]  # never synced -> due; RBI only as alerts
    db.commit()
    assert schedule_auto_sync(db) == []  # just attempted -> not due again until the interval passes
    jobs = db.scalars(select(IngestionJob).where(IngestionJob.job_type == "discover")).all()
    assert db.scalar(select(IngestionJob).where(IngestionJob.job_type == "rbi_alerts")) is not None
    sebi = db.scalar(select(RegulatoryAuthority).where(RegulatoryAuthority.code == "SEBI"))
    assert len(jobs) == 1 and jobs[0].authority_id == sebi.id and jobs[0].payload["auto"] is True


def test_watch_folder_imports_pdf_and_matches_rbi_alert(db, tmp_path, monkeypatch):
    import os

    from sqlalchemy import select

    from app.core.config import get_settings
    from app.ingestion.manual import ALERT, AWAITING, pending_alerts, scan_watch_folder
    from app.models import IngestionJob, RegulatoryAuthority
    from app.workers import queue
    from tests.fixtures import pa_direction_v1

    monkeypatch.setattr(get_settings(), "watch_folder", tmp_path)
    rbi = db.scalar(select(RegulatoryAuthority).where(RegulatoryAuthority.code == "RBI"))
    alert = queue.enqueue(db, ALERT, authority_id=rbi.id, source_url="https://rbi.org.in/Scripts/NotificationUser.aspx?Id=1",
                          payload={"title": "Synthetic circular", "published": "2099-01-02", "document_type": "circular",
                                   "pdf_url": "https://rbidocs.rbi.org.in/rdocs/notification/PDFs/NTABC123.PDF"})
    alert.status = AWAITING
    db.commit()
    assert [a["file_name"] for a in pending_alerts(db)] == ["NTABC123.PDF"]

    scan_watch_folder(db)  # creates RBI/ SEBI/ IRDAI/
    pdf = tmp_path / "RBI" / "ntabc123 (1).pdf"  # Chrome's duplicate-download name
    pdf.write_bytes(pa_direction_v1())
    (tmp_path / "RBI" / "notes.txt").write_text("ignored")
    bad = tmp_path / "SEBI" / "fake.pdf"
    bad.write_bytes(b"not a pdf")
    old = 1_000_000_000
    os.utime(pdf, (old, old))
    os.utime(bad, (old, old))

    assert scan_watch_folder(db) == ["RBI/ntabc123 (1).pdf"]
    db.commit()
    job = db.scalar(select(IngestionJob).where(IngestionJob.job_type == "ingest_upload"))
    assert job.organization_id is None and job.payload["title"] == "Synthetic circular"
    assert job.payload["source_url"].endswith("Id=1") and job.payload["publication_date"] == "2099-01-02"
    assert (tmp_path / "RBI" / "imported" / "ntabc123 (1).pdf").exists()
    assert (tmp_path / "SEBI" / "rejected" / "fake.pdf.reason.txt").exists()
    assert (tmp_path / "RBI" / "notes.txt").exists()
    assert pending_alerts(db) == []  # the alert is resolved by the import


def test_title_extraction_handles_rbi_layouts():
    from app.ingestion.metadata import _guess_title

    wrapped = ("भारतीय रिज़र्व बैंक\nRESERVE BANK OF INDIA\nRBI/CEPD/2025-26/381\nJanuary 14, 2026\n\n"
               "Reserve Bank of India (Commercial Banks - Internal Ombudsman) Directions, \n2026\n\nIn exercise of ...")
    assert _guess_title(wrapped, None) == \
        "Reserve Bank of India (Commercial Banks - Internal Ombudsman) Directions, 2026"
    nested = ("RESERVE BANK OF INDIA\nApril 30, 2026\n\nReserve Bank of India [Disbursement of Government Pension by "
              "Agency Banks \n(ABs)] Directions, 2026 (Updated as on June 24, 2026)\n\nTable of Contents")
    assert _guess_title(nested, None) == ("Reserve Bank of India [Disbursement of Government Pension by Agency Banks "
                                          "(ABs)] Directions, 2026 (Updated as on June 24, 2026)")
    self_named = ("RESERVE BANK OF INDIA\nIndex\nShort Title and Commencement\n\n(a) These Directions shall be called "
                  "the \u201cDigital Payments - E-mandate \nFramework, 2026\u201d.")
    assert _guess_title(self_named, None) == "Digital Payments - E-mandate Framework, 2026"
    salutation = ("RESERVE BANK OF INDIA\nJuly 2, 2018\nThe Chairman / Managing Director\nAll Nationalized banks\n\n"
                  "Dear Sir/Madam,\n\nMaster Directions on Relief/Savings Bonds \n \nThe rules and regulations ...")
    assert _guess_title(salutation, None) == "Master Directions on Relief/Savings Bonds"


def test_refresh_metadata_fixes_titles_and_topics(make_user, db, capsys):
    from sqlalchemy import select

    from app.cli import refresh_metadata
    from app.models import IngestionJob, RegulatoryDocument

    api, _ = make_user()
    upload(api, pa_direction_v1())
    doc = db.scalar(select(RegulatoryDocument))
    good_title, good_topics = doc.title, list(doc.topics)
    doc.title, doc.topics = "Directions, 2026", ["insurance"]  # what the old extractor might have produced
    db.commit()
    refresh_metadata("RBI")
    db.expire_all()
    doc = db.get(RegulatoryDocument, doc.id)
    assert doc.title == good_title and doc.topics == good_topics
    assert db.scalar(select(IngestionJob).where(IngestionJob.job_type == "reindex")) is not None
    assert "titles on 1 document" in capsys.readouterr().out


def test_document_viewer_renders_highlighted_page_for_visible_documents(make_user, db):
    from sqlalchemy import select

    from app.models import DocumentChunk, RegulatoryDocument

    api, _ = make_user()
    upload(api, pa_direction_v1())
    doc = db.scalar(select(RegulatoryDocument))
    chunk = db.scalar(select(DocumentChunk).where(DocumentChunk.document_id == doc.id).order_by(DocumentChunk.chunk_index))
    base = f"/api/documents/{doc.id}/versions/{chunk.version_id}"
    info = api.get(f"{base}/viewer").json()
    assert info["page_count"] >= 1 and info["title"] == doc.title and info["download_url"].endswith("/download")
    plain = api.get(f"{base}/pages/1.png")
    lit = api.get(f"{base}/pages/1.png", params={"chunk": str(chunk.id)})
    assert plain.status_code == lit.status_code == 200 and lit.content[:8] == b"\x89PNG\r\n\x1a\n"
    assert plain.content != lit.content  # the cited passage is highlighted
    assert api.get(f"{base}/pages/999.png").status_code == 404
    other, _ = make_user(email="viewer-other@example.com", org="Other Org")
    assert other.get(f"{base}/viewer").status_code == 404
    assert other.get(f"{base}/pages/1.png").status_code == 404
