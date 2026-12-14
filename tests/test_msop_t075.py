"""T-075: the T-072, T-074 and T-076 findings, and decision 020. Route and rule tests
first; source pins for the screen code (node cannot run here). Fake people only."""

from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import db, msop_rules, msop_store
from app.main import app
from msop_helpers import make_person, sign_in

STATIC = Path(__file__).resolve().parent.parent / "app" / "static"
BIG = 10 ** 20


def js(name):
    return (STATIC / name).read_text(encoding="utf-8")


def day(offset):
    return (date.today() + timedelta(days=offset)).isoformat()


@pytest.fixture
def client(tmp_path):
    db.set_db_path(str(tmp_path / "test.db"))
    with TestClient(app) as test_client:
        yield test_client
    db.set_db_path(db.DEFAULT_DB_PATH)


@pytest.fixture
def world(client):
    return {"kx": make_person("kx", "KX Manager", is_manager=True),
            "root": make_person("root", "Root Admin", is_admin=True),
            "ann": make_person("ann", "Ann")}


def project(owner, name, start, end, account=None):
    return msop_store.create_project(name, owner["id"], start, end,
                                     account_name=account, at=date.today())


# --- decision 020: the count line "N of M projects in YEAR" ----------------------------

def test_d020_the_total_counts_every_project_that_is_not_cancelled_in_any_year(client, world):
    year = date.today().year
    done = project(world["ann"], "This year", f"{year}-01-05", f"{year}-02-05",
                   account="Contoso")
    msop_store.set_actual_end(done["id"], f"{year}-02-01", "kx", date.today())
    long_ago = project(world["ann"], "Long ago", f"{year - 3}-01-05", f"{year - 3}-02-05")
    msop_store.set_actual_end(long_ago["id"], f"{year - 3}-02-01", "kx", date.today())
    nobody = project(world["ann"], "Unassigned", f"{year}-03-05", f"{year}-04-05")
    with db.connect() as connection:
        connection.execute("DELETE FROM project_assignment WHERE project_id = ?",
                           (nobody["id"],))
    gone = project(world["ann"], "Gone", f"{year}-01-05", f"{year}-02-05")
    msop_store.cancel_project(gone["id"], f"{year}-01-10", "Fake reason", "kx", date.today())
    sign_in(client, "kx")
    plain = client.get("/api/msop/performance").json()
    assert (plain["project_count"], plain["project_total"]) == (1, 3)
    narrowed = client.get("/api/msop/performance", params={"accounts": ["Fabrikam"]}).json()
    assert (narrowed["project_count"], narrowed["project_total"]) == (0, 3)


# --- decision 020: the Gantt window is at most 10 years -------------------------------

def test_d020_gantt_accepts_exactly_ten_years(client, world):
    sign_in(client, "kx")
    ok = client.get("/api/msop/gantt", params={"from": "2026-01-01", "to": "2036-01-01"})
    assert ok.status_code == 200


def test_d020_gantt_refuses_one_day_more_than_ten_years(client, world):
    sign_in(client, "kx")
    refused = client.get("/api/msop/gantt", params={"from": "2026-01-01", "to": "2036-01-02"})
    assert refused.status_code == 422
    assert "10 years" in refused.json()["detail"]


def test_d020_the_ten_year_edge_holds_for_a_leap_day(client, world):
    sign_in(client, "kx")
    assert client.get("/api/msop/gantt", params={
        "from": "2024-02-29", "to": "2034-02-28"}).status_code == 200
    assert client.get("/api/msop/gantt", params={
        "from": "2024-02-29", "to": "2034-03-01"}).status_code == 422


# --- T-072 N1: an id the database cannot hold is a 404 (path) or a 422 (body) ---------

@pytest.mark.parametrize("path", [
    f"/api/msop/projects/-{BIG}",
    f"/api/msop/projects/{BIG}.0",
    "/api/msop/projects/" + "1" * 4301,
    f"/api/msop/stakeholders?project_id=-{BIG}",
], ids=["negative", "float", "4301-digits", "query"])
def test_t072_n1_a_huge_id_in_the_path_or_query_is_never_a_500(client, world, path):
    sign_in(client, "kx")
    assert client.get(path).status_code in (404, 422)


def test_t072_n1_the_listed_kx_cases_give_404(client, world):
    sign_in(client, "kx")
    for path in (f"/api/msop/projects/-{BIG}", f"/api/msop/projects/{BIG}.0",
                 "/api/msop/projects/" + "1" * 4301):
        assert client.get(path).status_code == 404, path[:50]


def test_t072_n1_a_huge_id_in_a_body_is_a_422(client, world):
    sign_in(client, "kx")
    made = client.post("/api/msop/projects", json={
        "name": "Fake", "lead_id": BIG, "start_date": "2026-01-01",
        "expected_end": "2026-02-01"})
    assert made.status_code == 422
    real = project(world["ann"], "Real", "2026-01-01", "2026-02-01")
    put = client.put(f"/api/msop/projects/{real['id']}/assignments", json={
        "assignments": [{"person_id": BIG, "role": "lead"}]})
    assert put.status_code == 422
    assert msop_store.lead_id(real["id"]) == world["ann"]["id"]  # nothing half-written


def test_t072_n1_a_huge_person_id_on_the_people_route_is_404(client, world):
    sign_in(client, "root")
    assert client.put(f"/api/msop/people/{BIG}", json={"disabled": True}).status_code == 404
    assert client.put(f"/api/msop/people/-{BIG}", json={"disabled": True}).status_code == 404


# --- T-072 N2/N3: a dialog's 404 and a phase write on a deleted project ---------------

def test_t072_n2_the_project_dialog_tells_a_gone_item_from_a_gone_project():
    text = js("msop_project.js")
    assert "This item was deleted" in text
    assert "This project was deleted or doesn't exist." in text
    assert "onMissing(error)" in text and "gone(); return null;" in text


def test_t072_n3_a_phase_write_on_a_deleted_project_goes_to_the_missing_page():
    text = js("msop_project.js")
    phase_act = text.split("async function phaseAct(")[1].split("\n    }\n")[0]
    assert "problem.status === 404" in phase_act and "missing()" in phase_act


# --- T-074 N2: "n hidden" counts only what the toggle would bring into the window -----

def test_t074_n2_an_archived_project_outside_the_window_is_not_counted_as_hidden(client, world):
    inside = project(world["ann"], "Inside", day(-90), day(-60))
    outside = project(world["ann"], "Outside", day(-900), day(-800))
    nodates = project(world["ann"], "Elsewhere", day(-400), day(-390))
    for p, end in ((inside, day(-50)), (outside, day(-790)), (nodates, day(-380))):
        msop_store.set_actual_end(p["id"], end, "kx", date.today())
    sign_in(client, "kx")
    window = {"from": day(-120), "to": day(30)}
    body = client.get("/api/msop/gantt", params=window).json()
    assert body["lanes"] == [] and body["hidden_old_completed"] == 1
    shown = client.get("/api/msop/gantt", params={**window, "show_old_completed": True}).json()
    assert [lane["name"] for lane in shown["lanes"]] == ["Inside"]
    assert shown["hidden_old_completed"] == 0


# --- T-076: people ---------------------------------------------------------------------

def test_t076_n4_the_people_list_says_who_has_no_password(client, world):
    with db.connect() as connection:
        connection.execute(
            "INSERT INTO person (handle, display_name, password_hash) VALUES ('zed', 'Zed', '')")
    sign_in(client, "root")
    listed = {p["handle"]: p for p in client.get("/api/msop/people?include_disabled=true").json()}
    assert listed["zed"]["has_password"] is False
    assert listed["ann"]["has_password"] is True
    assert "password_hash" not in str(listed)


def test_t076_n6_an_admin_who_resets_their_own_password_stays_signed_in(client, world):
    sign_in(client, "root")
    changed = client.put(f"/api/msop/people/{world['root']['id']}",
                         json={"password": "fake-password-9"})
    assert changed.status_code == 200
    assert client.get("/api/msop/me").status_code == 200


def test_t076_n6_resetting_someone_elses_password_does_not_start_a_session(client, world):
    sign_in(client, "root")
    client.put(f"/api/msop/people/{world['ann']['id']}", json={"password": "fake-password-9"})
    assert client.get("/api/msop/me").json()["handle"] == "root"


def test_d020_the_admin_can_tick_manager_and_admin_on_an_existing_person(client, world):
    sign_in(client, "root")
    target = world["ann"]["id"]
    done = client.put(f"/api/msop/people/{target}",
                      json={"is_manager": True, "is_admin": True}).json()
    assert done["is_manager"] is True and done["is_admin"] is True
    undone = client.put(f"/api/msop/people/{target}",
                        json={"is_manager": False, "is_admin": False}).json()
    assert undone["is_manager"] is False and undone["is_admin"] is False


def test_d020_the_last_enabled_admin_cannot_lose_admin_and_the_409_has_text(client, world):
    sign_in(client, "root")
    refused = client.put(f"/api/msop/people/{world['root']['id']}", json={"is_admin": False})
    assert refused.status_code == 409
    assert refused.json()["detail"] == "There must be at least one enabled admin."


def test_t076_n10_the_last_admin_check_and_the_write_share_one_immediate_transaction(
        client, world, monkeypatch):
    other = make_person("sam", "Sam Fake", is_admin=True)
    log = []
    real = db.connect
    counter = iter(range(1, 1000))

    def traced():
        connection = real()
        number = next(counter)
        connection.set_trace_callback(lambda sql: log.append((number, sql)))
        return connection
    monkeypatch.setattr(db, "connect", traced)
    sign_in(client, "root")
    log.clear()
    assert client.put(f"/api/msop/people/{other['id']}", json={"disabled": True}).status_code == 200
    for number in {n for n, _ in log}:
        statements = [sql for n, sql in log if n == number]
        if any("COUNT(*)" in s and "is_admin" in s for s in statements):
            assert any("BEGIN IMMEDIATE" in s for s in statements)
            assert any(s.startswith("UPDATE person SET disabled") for s in statements)
            return
    pytest.fail("the admin count was not read")


# --- T-076 N8/N9 and the decision-019 year rules ---------------------------------------

def test_t076_n8_years_are_a_pure_rule_in_msop_rules():
    today = date(2026, 6, 1)
    found = msop_rules.performance_years([
        {"start_date": "2024-02-01", "expected_end": "2024-03-01", "actual_end": None,
         "cancelled_on": None, "expectations": []}], today)
    assert found == [2024, 2025, 2026]


def test_d019_a_year_that_enters_only_through_an_assessed_on_is_listed():
    today = date(2026, 6, 1)
    found = msop_rules.performance_years([
        {"start_date": "2026-01-01", "expected_end": "2026-12-01", "actual_end": None,
         "cancelled_on": None,
         "expectations": [{"state": "met", "assessed_on": "2023-05-05"},
                          {"state": "not_assessed", "assessed_on": "2020-05-05"}]}], today)
    assert found == [2023, 2024, 2025, 2026]


def test_d019_dates_outside_2000_to_2100_are_left_out_of_the_years():
    today = date(2026, 6, 1)
    found = msop_rules.performance_years([
        {"start_date": "1990-01-01", "expected_end": "2101-01-01", "actual_end": None,
         "cancelled_on": None,
         "expectations": [{"state": "met", "assessed_on": "1999-05-05"}]}], today)
    assert found == [2026]


def test_d019_the_years_route_lists_an_assessed_year_and_leaves_out_1990(client, world):
    this_year = date.today().year
    old = project(world["ann"], "Old", "1990-01-01", "1990-02-01")
    item = msop_store.create_expectation(old["id"], "Fake item", "kx", at=date.today())
    msop_store.update_expectation(item["id"], {"state": "met"}, date(this_year - 2, 5, 1),
                                  "kx", at=date.today())
    sign_in(client, "kx")
    assert client.get("/api/msop/performance").json()["years"] == [
        this_year - 2, this_year - 1, this_year]


def test_t076_n9_the_csv_has_only_its_header_when_nothing_matches(client, world):
    project(world["ann"], "Running", day(-5), day(5))
    sign_in(client, "kx")
    body = client.get("/api/msop/performance.csv",
                      params={"statuses": ["completed"]}).content.decode("utf-8-sig")
    assert len(body.strip().splitlines()) == 1


# --- source pins ------------------------------------------------------------------------

def test_i1_the_moved_earlier_marker_is_an_ink_tick_above_the_bar():
    css = (STATIC / "msop.css").read_text(encoding="utf-8")
    back = css.split(".msop-g-back {")[1].split("}")[0]
    assert "z-index: 2" in back and "#16171a" in back and "#d4282f" not in back
    gantt = js("msop_gantt.js")
    paint = gantt.split("function paintTrack(")[1]
    # appended after the forward segments and the red late part
    assert paint.index("segments.forEach") < paint.index('class: "msop-g-back"')
    assert paint.index("msop-g-late") < paint.index('class: "msop-g-back"')


def test_i1_the_moved_earlier_marker_is_hidden_past_a_completed_end():
    gantt = js("msop_gantt.js")
    assert "if (done && num(seg.to) > num(end)) return;" in gantt


def test_n4_phases_are_pale_grey_strips_in_the_lane_track():
    css = (STATIC / "msop.css").read_text(encoding="utf-8")
    strip = css.split(".msop-g-phase {")[1].split("}")[0]
    assert "#e6e7ea" in strip
    assert "msop-g-phaserow" not in css and "msop-g-phaserow" not in js("msop_gantt.js")
    gantt = js("msop_gantt.js")
    assert "if (isOpen) paintPhases(track, l, w, today);" in gantt
    assert "text: ph.name" in gantt.split("function paintPhases(")[1]


def test_n5_enter_on_a_gantt_bar_keeps_focus():
    gantt = js("msop_gantt.js")
    toggle = gantt.split("const toggle = () => {")[1].split("};")[0]
    assert "repaint();" in toggle and ".focus()" in toggle.split("repaint();")[1]


def test_t074_i1_a_change_of_assessment_patches_the_data_not_only_the_drawn_rows():
    ex = js("msop_expectations.js")
    patch = ex.split("function patchRow(")[1].split("\n    }\n")[0]
    assert "current.groups" in patch and "p.summary.met += delta" in patch
    # the data is patched before the drawn views are
    assert patch.index("p.summary.met += delta") < patch.index("registry.rows.get(")


def test_t074_n4_expectations_filters_are_person_account_status_project_assessment():
    ex = js("msop_expectations.js")
    assert 'person: "Person", order: ["person", "account", "status"]' in ex
    assert ex.index('"Project"') < ex.index('"Assessment"')
    assert ex.index("filterDropdowns(") < ex.index('"Project"')
    overview = js("msop_overview.js")
    assert 'options.person || "Assignee"' in overview   # A and C keep "Assignee"


def test_t074_n5_focus_returns_to_the_heading_after_folding():
    ex = js("msop_expectations.js")
    click = ex.split("onclick: () => { setOpen(group.person.id, !open);")[1].split("}")[0]
    assert "focusHeading(group.person.id)" in click
    assert "data-person" in ex.split("function focusHeading(")[1][:200]


def test_t074_n6_act_shows_the_plain_message_on_a_404():
    ex = js("msop_expectations.js")
    act = ex.split("async function act(")[1].split("\n    }\n")[0]
    assert "problem.status === 404" in act and "was deleted" in act


def test_t074_n1_projects_without_assignees_are_left_out_of_the_choices(client, world):
    nobody = project(world["ann"], "Unassigned", day(-5), day(5))
    with db.connect() as connection:
        connection.execute("DELETE FROM project_assignment WHERE project_id = ?",
                           (nobody["id"],))
    project(world["ann"], "Staffed", day(-5), day(5))
    sign_in(client, "kx")
    names = [c["name"] for c in client.get("/api/msop/expectations").json()["choices"]]
    assert names == ["Staffed"]


def test_t074_n1_the_button_label_refreshes_when_the_code_unticks_a_project():
    ex = js("msop_expectations.js")
    assert ex.count("projectDropdown.refresh()") >= 2
    assert "wrap.refresh = " in js("msop_overview.js")


def test_d020_the_gantt_refuses_a_window_over_ten_years_on_the_client_too():
    gantt = js("msop_gantt.js")
    refused = gantt.split("function refuse(")[1].split("\n    }\n")[0]
    assert "10 years" in gantt and "clear(lanesBox)" in refused
    assert "tenYears" in gantt


def test_d020_people_has_the_manager_and_admin_ticks_on_an_existing_person():
    people = js("msop_people.js")
    assert 'flagBox(p, "is_manager", "Supervisor")' in people
    assert 'flagBox(p, "is_admin", "Admin")' in people
    flag = people.split("async function setFlag(")[1].split("function flagBox(")[0]
    # the server's refusal (409 for the last admin) shows inline, and the tick goes back
    assert "error.textContent = problem.message" in flag and "box.checked = !box.checked" in flag


def test_t076_n1_a_missing_expected_end_reads_no_expected_end():
    perf = js("msop_performance.js")
    on_time = perf.split("function onTime(")[1].split("function judgedIn(")[0]
    assert '"No expected end"' in on_time and "late === null" in on_time


def test_t076_n2_a_kept_account_that_is_not_a_choice_is_dropped_on_mount():
    perf = js("msop_performance.js")
    mount = perf[perf.index("async function mount"):]
    assert "kept.accounts.delete(a)" in mount
    assert mount.index("kept.accounts.delete(a)") < mount.index("await load();")


def test_t076_n3_focus_returns_after_a_redraw_of_performance_and_people():
    perf = js("msop_performance.js")
    assert 'data-person-id' in perf and "again.focus()" in perf.split("const toggle = () => {")[1][:400]
    assert "data-year" in perf and "focusYear" in perf
    people = js("msop_people.js")
    load = people.split("async function load()")[1].split("const send =")[0]
    assert "focusKey" in load and "again.focus()" in load
    assert people.count("focusKey = ") >= 3


def test_t076_n4_people_shows_no_password_for_a_person_without_one():
    people = js("msop_people.js")
    assert "No password" in people and "p.has_password" in people and "Set password" in people


def test_t076_n5_people_refreshes_the_shared_people_list_after_a_change():
    assert "ctx.changed" in js("msop_people.js")
    shell = js("msop_shell.js")
    changed = shell.split("window.MSOP.settings.mount(root,")[1][:900]
    assert "state.people.splice(" in changed and '"/api/msop/people"' in changed


def test_t076_n7_the_people_menu_entry_is_filtered_for_non_admins():
    text = js("msop_shell.js")
    assert "TABS.filter((tab) => !tab.staff || state.me.is_admin || state.me.is_manager)" in text


def test_t076_n7_the_people_screen_clears_both_password_inputs():
    people = js("msop_people.js")
    assert people.count('password.input.value = ""') == 2


def test_t076_n7_performance_drops_a_reply_older_than_the_latest_request():
    perf = js("msop_performance.js")
    assert perf.count("ticket !== latest") >= 2
