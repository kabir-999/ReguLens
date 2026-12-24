"""Role and permission catalogue (single source of truth, seeded by migration/CLI)."""

from __future__ import annotations

PERMISSIONS: dict[str, str] = {
    "documents.read": "Browse and read regulatory documents",
    "documents.upload": "Upload private documents for the organization",
    "documents.manage_global": "Manage the shared public regulatory corpus",
    "ingestion.view": "View ingestion jobs",
    "ingestion.run": "Trigger regulator discovery and global ingestion",
    "graph.read": "Explore the regulatory knowledge graph",
    "assistant.use": "Use the regulatory research assistant",
    "changes.read": "View detected regulatory changes",
    "changes.review": "Confirm or dismiss detected changes",
    "changes.analyze": "Run version comparisons",
    "impact.read": "View impact assessments and obligations",
    "impact.run": "Run impact assessments and manage business profiles",
    "impact.review": "Review obligation applicability",
    "tasks.read": "View compliance tasks",
    "tasks.create": "Create compliance tasks",
    "tasks.update": "Update tasks, comment and attach evidence",
    "tasks.approve": "Approve, close or reject tasks and AI action plans",
    "reports.read": "View generated reports",
    "reports.generate": "Generate reports",
    "reports.export": "Export reports as PDF",
    "org.members.read": "View organization members",
    "org.members.manage": "Add, remove and change roles of members",
    "audit.read": "Read the organization audit log",
    "admin.system": "Platform administration (super admin)",
}

_VIEWER = {
    "documents.read",
    "graph.read",
    "changes.read",
    "impact.read",
    "tasks.read",
    "reports.read",
    "org.members.read",
}
_ANALYST = _VIEWER | {
    "assistant.use",
    "changes.analyze",
    "impact.run",
    "tasks.create",
    "tasks.update",
    "reports.generate",
    "reports.export",
    "documents.upload",
}
_REVIEWER = _VIEWER | {
    "assistant.use",
    "changes.review",
    "impact.review",
    "tasks.update",
    "tasks.approve",
    "reports.generate",
    "reports.export",
}
_ORG_ADMIN = _ANALYST | _REVIEWER | {"org.members.manage", "audit.read", "ingestion.view"}
_SUPER = set(PERMISSIONS)

ROLES: dict[str, dict] = {
    "super_admin": {"name": "Super Admin", "rank": 100, "permissions": _SUPER,
                    "description": "Platform operator: ingestion, global corpus, system health"},
    "org_admin": {"name": "Organization Admin", "rank": 80, "permissions": _ORG_ADMIN,
                  "description": "Manages members and all organization workflows"},
    "reviewer": {"name": "Reviewer", "rank": 60, "permissions": _REVIEWER,
                 "description": "Reviews and approves compliance work"},
    "compliance_analyst": {"name": "Compliance Analyst", "rank": 40, "permissions": _ANALYST,
                           "description": "Researches regulations and prepares compliance work"},
    "viewer": {"name": "Viewer", "rank": 10, "permissions": _VIEWER, "description": "Read-only access"},
}

ASSIGNABLE_ORG_ROLES = ("org_admin", "reviewer", "compliance_analyst", "viewer")


def permissions_for(role_key: str, is_superadmin: bool = False) -> frozenset[str]:
    perms = set(ROLES.get(role_key, {}).get("permissions", set()))
    if is_superadmin:
        perms |= _SUPER
    return frozenset(perms)
