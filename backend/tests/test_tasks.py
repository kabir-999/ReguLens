from __future__ import annotations

from tests.fixtures import kyc_circular


def test_task_lifecycle_comments_and_activity(org_with_roles):
    analyst, reviewer = org_with_roles["compliance_analyst"], org_with_roles["reviewer"]
    analyst_id = analyst.get("/api/auth/me").json()["id"]
    t = analyst.post("/api/tasks", json={"title": "Review escrow controls", "priority": "high",
                                         "assignee_id": analyst_id, "due_date": "2099-01-31"}).json()
    assert t["status"] == "open" and t["assignee"]["id"] == analyst_id
    assert analyst.post(f"/api/tasks/{t['id']}/comments", json={"body": "Started review"}).status_code == 201
    # invalid transition
    r = analyst.post(f"/api/tasks/{t['id']}/transition", json={"status": "completed"})
    assert r.status_code == 409
    analyst.post(f"/api/tasks/{t['id']}/transition", json={"status": "in_progress"})
    analyst.post(f"/api/tasks/{t['id']}/transition", json={"status": "awaiting_approval"})
    # rejection requires a reason
    assert reviewer.post(f"/api/tasks/{t['id']}/transition", json={"status": "rejected"}).status_code == 422
    r = reviewer.post(f"/api/tasks/{t['id']}/transition", json={"status": "completed", "comment": "Evidence adequate"})
    assert r.status_code == 200
    detail = r.json()
    actions = [a["action"] for a in detail["activity"]]
    assert actions.count("status_changed") == 3 and "created" in actions and "commented" in actions
    assert len(detail["comments"]) == 2
    # closed tasks are immutable until reopened by an approver
    assert analyst.patch(f"/api/tasks/{t['id']}", json={"title": "Changed title"}).status_code == 409
    assert analyst.post(f"/api/tasks/{t['id']}/transition", json={"status": "open"}).status_code == 403
    assert reviewer.post(f"/api/tasks/{t['id']}/transition", json={"status": "open"}).status_code == 200


def test_segregation_of_duties(org_with_roles):
    reviewer = org_with_roles["reviewer"]
    admin = org_with_roles["org_admin"]
    rid = reviewer.get("/api/auth/me").json()["id"]
    t = admin.post("/api/tasks", json={"title": "Self approval attempt", "assignee_id": rid}).json()
    reviewer.post(f"/api/tasks/{t['id']}/transition", json={"status": "in_progress"})
    reviewer.post(f"/api/tasks/{t['id']}/transition", json={"status": "awaiting_approval"})
    r = reviewer.post(f"/api/tasks/{t['id']}/transition", json={"status": "completed"})
    assert r.status_code == 403 and "Segregation" in r.json()["detail"]
    assert admin.post(f"/api/tasks/{t['id']}/transition", json={"status": "completed"}).status_code == 200


def test_evidence_upload_and_download(org_with_roles):
    analyst = org_with_roles["compliance_analyst"]
    t = analyst.post("/api/tasks", json={"title": "Attach board approval"}).json()
    r = analyst.post(f"/api/tasks/{t['id']}/evidence", files={"file": ("board.pdf", kyc_circular(), "application/pdf")},
                     data={"note": "Board minutes"})
    assert r.status_code == 201
    ev = r.json()["evidence"][0]
    assert ev["filename"] == "board.pdf" and len(ev["sha256"]) == 64
    dl = analyst.get(f"/api/tasks/{t['id']}/evidence/{ev['id']}")
    assert dl.status_code == 200 and dl.content.startswith(b"%PDF")
    bad = analyst.post(f"/api/tasks/{t['id']}/evidence", files={"file": ("x.exe", b"MZ\x90\x00\x03", "application/octet-stream")})
    assert bad.status_code == 422


def test_task_filters_and_counts(org_with_roles):
    analyst = org_with_roles["compliance_analyst"]
    me = analyst.get("/api/auth/me").json()["id"]
    analyst.post("/api/tasks", json={"title": "Mine overdue", "assignee_id": me, "due_date": "2000-01-01"})
    analyst.post("/api/tasks", json={"title": "Unassigned item", "priority": "critical"})
    assert analyst.get("/api/tasks", params={"assignee": "me"}).json()["total"] == 1
    assert analyst.get("/api/tasks", params={"overdue": True}).json()["items"][0]["overdue"] is True
    assert analyst.get("/api/tasks", params={"priority": "critical"}).json()["total"] == 1
    assert analyst.get("/api/tasks", params={"q": "unassigned"}).json()["total"] == 1
    assert analyst.get("/api/tasks").json()["status_counts"]["open"] == 2


def test_task_delete_rules(org_with_roles):
    analyst, admin, viewer = org_with_roles["compliance_analyst"], org_with_roles["org_admin"], org_with_roles["viewer"]
    t = analyst.post("/api/tasks", json={"title": "Temporary task"}).json()
    assert viewer.delete(f"/api/tasks/{t['id']}").status_code == 403
    t2 = admin.post("/api/tasks", json={"title": "Admin created task"}).json()
    assert analyst.delete(f"/api/tasks/{t2['id']}").status_code == 403
    assert analyst.delete(f"/api/tasks/{t['id']}").status_code == 200


def test_notifications_on_approval_request(org_with_roles):
    analyst, reviewer = org_with_roles["compliance_analyst"], org_with_roles["reviewer"]
    t = analyst.post("/api/tasks", json={"title": "Needs approval"}).json()
    analyst.post(f"/api/tasks/{t['id']}/transition", json={"status": "in_progress"})
    analyst.post(f"/api/tasks/{t['id']}/transition", json={"status": "awaiting_approval"})
    n = reviewer.get("/api/notifications").json()
    assert n["unread"] >= 1 and any("Approval requested" in i["title"] for i in n["items"])
    assert reviewer.post("/api/notifications/read-all").status_code == 200
    assert reviewer.get("/api/notifications").json()["unread"] == 0


def test_dashboard_uses_real_data(org_with_roles):
    analyst = org_with_roles["compliance_analyst"]
    d0 = analyst.get("/api/dashboard").json()
    assert d0["metrics"]["indexed_regulations"] == 0 and d0["metrics"]["open_tasks"] == 0
    analyst.post("/api/tasks", json={"title": "Dashboard task", "due_date": "2099-05-01"})
    d1 = analyst.get("/api/dashboard").json()
    assert d1["metrics"]["open_tasks"] == 1
    assert d1["deadlines"][0]["title"] == "Dashboard task"
    assert any(a["action"] == "task_created" for a in d1["activity"])
