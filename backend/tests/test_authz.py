"""Authorization and organization-isolation tests."""

from __future__ import annotations

from tests.conftest import make_superadmin
from tests.fixtures import kyc_circular
from tests.test_ingestion import upload


def test_unauthenticated_requests_rejected():
    from tests.conftest import Api

    api = Api()
    for path in ("/api/dashboard", "/api/documents", "/api/tasks", "/api/reports", "/api/changes",
                 "/api/impact/profiles", "/api/audit-logs", "/api/admin/system", "/api/ingestion/jobs"):
        assert api.get(path).status_code == 401, path


def test_viewer_is_read_only(org_with_roles):
    viewer = org_with_roles["viewer"]
    assert viewer.get("/api/tasks").status_code == 200
    assert viewer.post("/api/tasks", json={"title": "Viewer task"}).status_code == 403
    assert viewer.post("/api/assistant/ask", json={"question": "anything at all"}).status_code == 403
    assert viewer.post("/api/impact/profiles", json={"name": "P", "entity_type": "nbfc"}).status_code == 403
    assert viewer.post("/api/reports", json={"report_type": "regulatory_change"}).status_code == 403
    assert viewer.post("/api/documents/upload", files={"file": ("k.pdf", kyc_circular(), "application/pdf")},
                       data={"authority": "RBI"}).status_code == 403


def test_analyst_cannot_approve_or_manage_members(org_with_roles):
    analyst, admin = org_with_roles["compliance_analyst"], org_with_roles["org_admin"]
    t = analyst.post("/api/tasks", json={"title": "Prepare escrow reconciliation SOP"}).json()
    for s in ("in_progress", "awaiting_approval"):
        assert analyst.post(f"/api/tasks/{t['id']}/transition", json={"status": s}).status_code == 200
    r = analyst.post(f"/api/tasks/{t['id']}/transition", json={"status": "completed"})
    assert r.status_code == 403
    assert analyst.post("/api/organization/members", json={"email": "x@example.com", "role": "viewer"}).status_code == 403
    assert analyst.get("/api/audit-logs").status_code == 403
    assert admin.get("/api/audit-logs").status_code == 200


def test_reviewer_can_approve(org_with_roles):
    analyst, reviewer = org_with_roles["compliance_analyst"], org_with_roles["reviewer"]
    t = analyst.post("/api/tasks", json={"title": "Update KYC policy"}).json()
    analyst.post(f"/api/tasks/{t['id']}/transition", json={"status": "in_progress"})
    analyst.post(f"/api/tasks/{t['id']}/transition", json={"status": "awaiting_approval"})
    r = reviewer.post(f"/api/tasks/{t['id']}/transition", json={"status": "completed", "comment": "Verified"})
    assert r.status_code == 200 and r.json()["status"] == "completed" and r.json()["approved_by"]


def test_admin_endpoints_require_superadmin(make_user):
    api, email = make_user()
    assert api.get("/api/admin/system").status_code == 403
    assert api.get("/api/metrics").status_code == 403
    assert api.post("/api/ingestion/discover", json={"authority": "RBI"}).status_code == 403
    assert api.post("/api/ingestion/graph/rebuild").status_code == 403
    make_superadmin(email)
    assert api.get("/api/admin/system").status_code == 200
    assert api.get("/api/metrics").status_code == 200


def test_irdai_automated_discovery_refused(make_user):
    api, email = make_user()
    make_superadmin(email)
    r = api.post("/api/ingestion/discover", json={"authority": "IRDAI"})
    assert r.status_code == 409 and "robots" in r.json()["detail"]


def test_cross_organization_isolation(make_user):
    a, _ = make_user(org="Alpha Bank")
    b, _ = make_user(org="Beta NBFC")
    # Org A data
    doc = upload(a, kyc_circular())
    task = a.post("/api/tasks", json={"title": "Alpha confidential task"}).json()
    profile = a.post("/api/impact/profiles", json={"name": "Alpha profile", "entity_type": "bank"}).json()
    # Org B sees none of it — and gets 404 (not 403) so existence is not revealed
    assert b.get(f"/api/documents/{doc['document_id']}").status_code == 404
    assert b.get("/api/documents").json()["total"] == 0
    assert b.get(f"/api/tasks/{task['id']}").status_code == 404
    assert b.patch(f"/api/tasks/{task['id']}", json={"title": "hijack"}).status_code == 404
    assert b.post(f"/api/tasks/{task['id']}/comments", json={"body": "hi"}).status_code == 404
    assert b.delete(f"/api/tasks/{task['id']}").status_code == 404
    assert b.get("/api/tasks").json()["total"] == 0
    assert b.put(f"/api/impact/profiles/{profile['id']}", json={"name": "Hijacked", "entity_type": "bank"}).status_code == 404
    assert b.post(f"/api/impact/profiles/{profile['id']}/assess").status_code == 404
    versions = a.get(f"/api/documents/{doc['document_id']}").json()["versions"]
    assert b.get(f"/api/documents/{doc['document_id']}/versions/{versions[0]['id']}/download").status_code == 404
    # B cannot assign A's members or reference A's objects
    a_me = a.get("/api/auth/me").json()
    r = b.post("/api/tasks", json={"title": "Assign to outsider", "assignee_id": a_me["id"]})
    assert r.status_code == 422
    # B cannot switch into A's organization
    r = b.post("/api/auth/switch-organization", json={"organization_id": a_me["active_organization"]["id"]})
    assert r.status_code == 404


def test_cannot_remove_last_admin(org_with_roles):
    admin = org_with_roles["org_admin"]
    me = admin.get("/api/auth/me").json()
    r = admin.patch(f"/api/organization/members/{me['id']}", json={"role": "viewer"})
    assert r.status_code == 409
    r = admin.delete(f"/api/organization/members/{me['id']}")
    assert r.status_code == 409


def test_permission_denials_are_audited(org_with_roles):
    viewer, admin = org_with_roles["viewer"], org_with_roles["org_admin"]
    viewer.post("/api/tasks", json={"title": "Denied task"})
    logs = admin.get("/api/audit-logs", params={"action": "permission_denied"}).json()
    assert logs["total"] >= 1 and logs["items"][0]["severity"] == "warning"
