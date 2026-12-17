"""Section locks and presence (decision 025). In memory, one worker, no data.

A lock is who + which section of which project (or which Settings tab). It lives on the
socket that took it: closing the socket, an unlock, or two minutes without activity
frees it. The write routes consult it, so the server enforces it, not only the screen.
"""

import re
import time

IDLE_SECONDS = 120


class Hold:
    def __init__(self, conn, person_id, name, at):
        self.conn, self.person_id, self.name, self.at = conn, person_id, name, at


class Locks:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.holds = {}          # (project_id or None, section) -> Hold

    def clear(self):
        self.holds.clear()

    def holder(self, project_id, section):
        key = (project_id, section)
        hold = self.holds.get(key)
        if hold and self.clock() - hold.at >= IDLE_SECONDS:
            del self.holds[key]
            return None
        return hold

    def take(self, project_id, section, conn, person_id, name, takeover=False, supervisor=False):
        """(True, hold) when taken; (False, the other holder) when refused."""
        current = self.holder(project_id, section)
        if current and current.conn != conn and current.person_id != person_id:
            if not (takeover and supervisor):
                return False, current
        hold = Hold(conn, person_id, name, self.clock())
        self.holds[(project_id, section)] = hold
        return True, hold

    def beat(self, project_id, section, conn):
        hold = self.holder(project_id, section)
        if hold and hold.conn == conn:
            hold.at = self.clock()
            return True
        return False

    def release(self, project_id, section, conn):
        hold = self.holds.get((project_id, section))
        if hold and hold.conn == conn:
            del self.holds[(project_id, section)]
            return True
        return False

    def release_connection(self, conn):
        gone = [key for key, hold in self.holds.items() if hold.conn == conn]
        for key in gone:
            del self.holds[key]
        return gone

    def expire(self):
        now = self.clock()
        gone = [key for key, hold in self.holds.items() if now - hold.at >= IDLE_SECONDS]
        for key in gone:
            del self.holds[key]
        return gone

    def for_project(self, project_id):
        return [{"section": section, "name": hold.name, "person_id": hold.person_id}
                for (pid, section), hold in list(self.holds.items()) if pid == project_id]

    def all_projects(self):
        """Every project-section hold (Settings holds are not project holds)."""
        return [{"project_id": pid, "section": section, "name": hold.name,
                 "person_id": hold.person_id}
                for (pid, section), hold in list(self.holds.items()) if pid is not None]

    def refusal(self, project_id, section, person_id):
        """The 423 text for a write by `person_id`, or None."""
        hold = self.holder(project_id, section)
        if hold and hold.person_id != person_id:
            return f"{hold.name} is editing this section."
        return None


LOCKS = Locks()

# Each existing write route and the section it belongs to, in one place.
# (method pattern, path pattern, how the project is found, section key)
# The project is found by the entity named first: "project" is the id in the path.
_ROUTES = [
    (r"PUT", r"/api/msop/projects/([^/]+)", "project", "details"),
    (r"PUT", r"/api/msop/projects/([^/]+)/(?:assignments|stakeholders)", "project", "people"),
    (r"POST|PUT", r"/api/msop/projects/([^/]+)/(?:deadline|actual-end)", "project", "dates"),
    (r"POST", r"/api/msop/projects/([^/]+)/phases", "project", "timeline"),
    (r"PUT|DELETE", r"/api/msop/phases/([^/]+)", "phase", "timeline"),
    (r"POST", r"/api/msop/projects/([^/]+)/milestones", "project", "timeline"),
    (r"PUT|DELETE", r"/api/msop/milestones/([^/]+)", "milestone", "timeline"),
    # QH's own routes, still reachable (decision 026): same section.
    (r"POST", r"/api/projects/([^/]+)/milestones", "project", "timeline"),
    (r"PUT|DELETE", r"/api/milestones/([^/]+)", "milestone", "timeline"),
    (r"DELETE", r"/api/phases/([^/]+)", "phase", "timeline"),
    (r"POST", r"/api/phases/([^/]+)/deliverables", "phase", "timeline"),
    (r"PUT|DELETE", r"/api/deliverables/([^/]+)", "deliverable", "timeline"),
    (r"POST", r"/api/msop/projects/([^/]+)/expectations", "project", "targets"),
    (r"PUT|DELETE", r"/api/msop/expectations/([^/]+)", "expectation", "targets"),
    (r"POST", r"/api/msop/projects/([^/]+)/state-rows", "project", "state"),
    (r"PUT|DELETE", r"/api/msop/state-rows/([^/]+)", "state_row", "state"),
    (r"PUT", r"/api/msop/governance", None, "settings:governance"),
    (r"PUT", r"/api/msop/labels", None, "settings:labels"),
    (r"PUT|DELETE", r"/api/msop/accounts/[^/]+/logo", None, "settings:accounts"),
    (r"POST|PUT", r"/api/msop/accounts(?:/[^/]+)?", None, "settings:accounts"),
    (r"POST|PUT|DELETE", r"/api/msop/(?:target|state-row)-templates(?:/[^/]+)?", None, "settings:templates"),
    (r"POST|PUT", r"/api/msop/people(?:/[^/]+)?", None, "settings:people"),
]

# Sections a page may ask to lock over /ws.
PROJECT_SECTIONS = {"details", "people", "dates", "timeline", "targets", "state"}
SETTINGS_SECTIONS = {"settings:governance", "settings:labels", "settings:accounts",
                     "settings:templates", "settings:people"}


MESSAGES = {"open", "lock", "unlock", "beat"}


def _send(client, message):
    try:
        client.queue.put_nowait(message)
    except Exception:       # a full queue: the page catches up on the next message
        pass


def who_name(client):
    """The name to show: the signed-in person's, else what /ws called the page."""
    person = getattr(client, "person", None)
    return (person["display_name"] or person["handle"]) if person else client.name


def _announce(project_id, clients, also=None):
    """Tell every page that has this project (or the Settings screen, None) open."""
    here, seen = [], set()
    pages = [c for c in list(clients.values())
             if getattr(c, "opened", False) and getattr(c, "open_project", None) == project_id]
    for page in pages:
        who = getattr(page, "person", None)
        pid = who["id"] if who else page.name
        if pid not in seen:
            seen.add(pid)
            here.append({"id": pid, "name": who_name(page)})
    message = {"type": "locks", "project_id": project_id, "locks": LOCKS.for_project(project_id),
               "here": here}
    if also is not None and also not in pages:
        pages.append(also)       # the page that asked hears the answer even before it said "open"
    for page in pages:
        _send(page, message)
    _tell_watchers(clients)


def _tell_watchers(clients):
    """The Targets screen shows every project: it hears the project holds as one list."""
    watchers = [c for c in list(clients.values()) if getattr(c, "watching", False)]
    if watchers:
        message = {"type": "locks_all", "locks": LOCKS.all_projects()}
        for page in watchers:
            _send(page, message)


def _valid(message):
    """(project id or None, section), or (False, section) when the request is not one."""
    section = str(message.get("section", ""))
    project_id = message.get("project_id")
    if section in SETTINGS_SECTIONS and project_id is None:
        return None, section
    if (section in PROJECT_SECTIONS and isinstance(project_id, int)
            and not isinstance(project_id, bool) and 0 < project_id < 2**62):
        return project_id, section
    return False, section


def handle(kind, message, client, conn, clients):
    person = getattr(client, "person", None)
    if person is not None and kind in ("lock", "beat"):
        # Rights are read again each time: a demoted or disabled person loses them at once.
        from app import msop_store
        person = msop_store.get_person(person["id"])
        if person is None or person.get("disabled"):
            return
    person_id = person["id"] if person else 0
    if kind == "open":
        before = client.open_project if getattr(client, "opened", False) else False
        project_id = message.get("project_id")
        if project_id is not None and not (isinstance(project_id, int) and 0 < project_id < 2**62):
            return
        client.opened, client.open_project = True, project_id
        client.watching = message.get("watch") == "projects"
        if before is not False and before != project_id:
            _announce(before, clients)
        _announce(project_id, clients)
        return
    project_id, section = _valid(message)
    if project_id is False:
        return
    if kind in ("lock", "beat") and person and not may_lock(person, project_id, section):
        _send(client, {"type": "refused", "project_id": project_id, "section": section,
                       "message": "You cannot edit this section."})
        return
    if kind == "lock":
        supervisor = bool(person and person["is_manager"])
        previous = LOCKS.holder(project_id, section)
        ok, hold = LOCKS.take(project_id, section, conn, person_id, who_name(client),
                              takeover=bool(message.get("takeover")), supervisor=supervisor)
        if not ok:
            _send(client, {"type": "refused", "project_id": project_id, "section": section,
                           "name": hold.name, "message": f"{hold.name} is editing this section."})
            return
        if previous and previous.conn != conn:
            old = clients.get(previous.conn)
            if old:
                _send(old, {"type": "lost", "project_id": project_id, "section": section,
                            "by": who_name(client), "reason": "took over"})
    elif kind == "unlock":
        if not LOCKS.release(project_id, section, conn):
            return
    elif kind == "beat":
        LOCKS.beat(project_id, section, conn)
        return
    _announce(project_id, clients, also=client)


def closed(conn, clients):
    """The socket went away: free what it held and update the pages it was visible to."""
    gone = LOCKS.release_connection(conn)
    page = clients.get(conn)
    for project_id in {key[0] for key in gone}:
        _announce(project_id, clients)
    if page is not None and getattr(page, "opened", False):
        page.opened = False
        page.watching = False
        _announce(page.open_project, clients)


def sweep(clients):
    """Idle locks (two minutes quiet) are freed; pages on that project are told."""
    for project_id, section in LOCKS.expire():
        _announce(project_id, clients)
        for page in list(clients.values()):
            here = getattr(page, "opened", False) and page.open_project == project_id
            if here or getattr(page, "watching", False):
                _send(page, {"type": "expired", "project_id": project_id, "section": section})


def _too_big(text):
    from app.msop_routes import id_out_of_range     # late: msop_routes imports this module
    return id_out_of_range(text)


def may_lock(person, project_id, section):
    """Same rights as the write route for the section; the project must exist."""
    from app import msop_permissions, msop_store
    if section in SETTINGS_SECTIONS:
        if section == "settings:people":
            return bool(person["is_admin"])
        return msop_permissions.can_edit_settings(person)
    if not msop_store.project_exists(project_id):
        return False
    if section == "people":
        return msop_permissions.can_edit_people_list(person, msop_store.lead_id(project_id))
    if section == "targets":
        return msop_permissions.can_write_expectations(person)
    return msop_permissions.can_edit_project(person, msop_store.assignee_ids(project_id))


def section_for(method, path):
    """(entity, entity id, section) for a write that is locked, else None."""
    path = path.rstrip("/")
    for methods, pattern, entity, section in _ROUTES:
        if method in methods.split("|"):
            found = re.fullmatch(pattern, path)
            if found:
                if not entity:
                    return (None, None, section)
                raw = found.group(1)
                if not (raw.isascii() and raw.isdigit()):
                    return (entity, None, section)      # lax id: refused with 404 (T-112)
                if _too_big(raw):
                    return None     # matches no row; the route answers 404
                return (entity, int(raw), section)
    return None
