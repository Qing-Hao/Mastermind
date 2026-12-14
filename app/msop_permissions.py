"""Who may do what (decision 011). Pure: no I/O, no database.

`write_rule` says which project (or which rule) a write route touches. The route
guard in `msop_routes` looks the project up and asks `can_edit_project`.
"""

import re

REFUSED_EDIT = "Only this project's assignees and supervisors can edit it"
REFUSED_PEOPLE = "Only this project's Lead and supervisors can change its people"
REFUSED_SETTINGS = "Only supervisors and the admin can change this."
REFUSED_MANAGER = "Only a supervisor can do this"


def can_edit_project(person, assignee_ids):
    return bool(person["is_manager"]) or person["id"] in assignee_ids


def can_edit_people_list(person, lead_id):
    """Decision 015: the project's current Lead and managers, not every assignee."""
    return bool(person["is_manager"]) or person["id"] == lead_id


def can_edit_settings(person):
    """Settings lists (accounts, templates, update standard, labels): supervisors and the admin."""
    return bool(person["is_manager"]) or bool(person["is_admin"])


def can_write_expectations(person):
    return bool(person["is_manager"])


# (method, path pattern, entity). The entity names what the id in the path is,
# and "manager" means KX only. Order does not matter: patterns are anchored.
_WRITE_ROUTES = (
    # Delete wipes KX's expectations and deadline log with it: managers only (decision 014).
    ("DELETE", r"/api/projects/(\d+)", "manager"),
    ("POST", r"/api/projects/(\d+)/milestones", "project"),
    ("DELETE", r"/api/phases/(\d+)", "phase"),
    ("POST", r"/api/phases/(\d+)/deliverables", "phase"),
    ("PUT", r"/api/deliverables/(\d+)", "deliverable"),
    ("DELETE", r"/api/deliverables/(\d+)", "deliverable"),
    ("PUT", r"/api/milestones/(\d+)", "milestone"),
    ("DELETE", r"/api/milestones/(\d+)", "milestone"),
    # Rights on the successor, the project that has to wait, decide a dependency.
    ("POST", r"/api/dependencies", "dependency_body"),
    ("DELETE", r"/api/dependencies/(\d+)", "dependency"),
    ("PUT", r"/api/settings", "manager"),
    # The rest of QH's write routes are KX only. Listed so a new route cannot
    # slip in on the fail-closed default without a test noticing.
    ("PUT", r"/api/sso", "manager"),
    ("POST", r"/api/sso/(?:test|disarm)", "manager"),
    ("POST", r"/api/sprints(?:/marks|/split|/table)?", "manager"),
    ("PUT", r"/api/sprints/\d+", "manager"),
    ("PATCH", r"/api/sprints/\d+/(?:blocks|cells)", "manager"),
    ("POST", r"/api/sprints/\d+/restore", "manager"),
    ("PUT", r"/api/template", "manager"),
    ("PATCH", r"/api/template/(?:blocks|cells)", "manager"),
    ("POST", r"/api/tracks/(?:insert|remove)", "manager"),
    ("PUT", r"/api/quarter-goals/[^/]+", "manager"),
    ("DELETE", r"/api/quarter-goals/[^/]+", "manager"),
    ("POST", r"/api/issues/test", "manager"),
    ("PUT", r"/api/issues/repos", "manager"),
    ("POST", r"/api/import", "manager"),
)


def write_rule(method, path):
    """What a request needs: `(entity, id)`, or None when it is not guarded.

    A write to an /api route that is not listed above needs a manager, so a route
    added later fails closed. Our own /api/msop/ routes check for themselves.
    """
    if path.startswith("/api/msop/"):
        return None
    if method == "GET" and path == "/api/export":
        return ("manager", None)
    if method in ("GET", "HEAD", "OPTIONS"):
        return None
    if not path.startswith("/api/"):
        return None
    for rule_method, pattern, entity in _WRITE_ROUTES:
        if method == rule_method:
            found = re.fullmatch(pattern, path)
            if found:
                return (entity, int(found.group(1)) if found.groups() else None)
    return ("manager", None)
