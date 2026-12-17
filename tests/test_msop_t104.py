"""T-104: fixes from the restyle audit. The Active icon colour resolves in a real
browser (I1), the Gantt table grid behaves per window (I2), and the grid layer sits
before the lanes so it paints behind the bars (N1). Fake people only."""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app import db, msop_locks, msop_store
from app.main import app
from msop_browser import drive_app, run_page
from msop_helpers import PASSWORD, make_person

SCRIPTS = ["msop_core.js", "msop_gantt.js"]


# --- I1: the Active icon is the accent teal, as computed by the browser -------------------

def test_the_active_icon_computes_to_the_accent_teal(tmp_path):
    out = run_page(tmp_path, ["msop_core.js"], """
      document.body.classList.add('msop-shell');
      const link = document.createElement('link');
      link.rel = 'stylesheet';
      link.href = %r;
      await new Promise((ok) => { link.onload = ok; link.onerror = ok; document.head.appendChild(link); });
      const icon = MSOP.statusIcon('active');
      document.body.appendChild(icon);
      const half = getComputedStyle(icon.querySelector('path'));
      const ring = getComputedStyle(icon.querySelector('circle'));
      out = { fill: half.fill, stroke: ring.stroke };
    """ % (Path_css()))
    assert out == {"fill": "rgb(15, 118, 110)", "stroke": "rgb(15, 118, 110)"}, out


def Path_css():
    from msop_browser import STATIC
    return (STATIC / "msop.css").as_uri()


# --- I2: the grid per window --------------------------------------------------------------

def grid(tmp_path, unit, anchor):
    return run_page(tmp_path, SCRIPTS, f"""
      const G = MSOP.gantt;
      const w = G.windowOf('{unit}', '{anchor}');
      const model = G.gridModel(w, '{anchor}');
      const header = G.gridHeader(model);
      const layer = G.gridLayer(model);
      const texts = (sel) => [...header.querySelectorAll(sel)].map((n) => n.textContent);
      out = {{ unit: model.unit, weekends: model.weekends.length,
               shaded: layer.querySelectorAll('.msop-g-weekend').length,
               top: texts('.msop-g-tier-top .msop-g-tick'),
               bottom: texts('.msop-g-tier-bottom .msop-g-tick') }};
    """)


def test_week_window_has_day_columns_with_saturday_and_sunday_shaded(tmp_path):
    out = grid(tmp_path, "week", "2026-12-16")      # Mon 14 Dec to Sun 20 Dec
    assert out["unit"] == "day" and len(out["bottom"]) == 7, out
    assert out["weekends"] == 2 and out["shaded"] == 2, out
    assert out["bottom"][0] == "Mon 14" and out["bottom"][5] == "Sat 19", out
    assert out["top"] == ["December 2026"], out


def test_month_window_has_week_columns_and_no_weekend_shading(tmp_path):
    out = grid(tmp_path, "month", "2026-12-16")
    assert out["unit"] == "week" and out["shaded"] == 0, out
    assert 5 <= len(out["bottom"]) <= 6, out
    assert out["bottom"][1] == "7 Dec", out       # Monday weeks
    assert out["top"] == ["December 2026"], out


def test_quarter_and_year_windows_have_month_columns_under_a_bigger_tier(tmp_path):
    quarter = grid(tmp_path, "quarter", "2026-11-10")
    assert quarter["unit"] == "month" and quarter["shaded"] == 0, quarter
    assert quarter["bottom"] == ["Oct", "Nov", "Dec"], quarter
    assert quarter["top"] == ["Q4 2026"], quarter
    year = grid(tmp_path, "year", "2026-06-01")
    assert year["unit"] == "month" and len(year["bottom"]) == 12, year
    assert year["bottom"][0] == "Jan" and year["bottom"][11] == "Dec", year
    assert year["top"] == ["Q1 2026", "Q2 2026", "Q3 2026", "Q4 2026"], year


def test_the_header_has_two_tiers_with_the_bigger_unit_on_top(tmp_path):
    out = run_page(tmp_path, SCRIPTS, """
      const G = MSOP.gantt;
      const model = G.gridModel(G.windowOf('quarter', '2026-11-10'), '2026-11-10');
      const tiers = [...G.gridHeader(model).querySelectorAll('.msop-g-tier')].map((n) => n.className);
      out = tiers;
    """)
    assert len(out) == 2 and "msop-g-tier-top" in out[0] and "msop-g-tier-bottom" in out[1], out


# --- N1: the grid layer is before the lanes -----------------------------------------------

@pytest.fixture
def client(tmp_path):
    db.set_db_path(str(tmp_path / "test.db"))
    msop_locks.LOCKS.clear()
    with TestClient(app) as test_client:
        yield test_client
    msop_locks.LOCKS.clear()
    db.set_db_path(db.DEFAULT_DB_PATH)


def test_the_grid_layer_comes_before_the_lanes_so_it_paints_behind_the_bars(client, tmp_path):
    ann = make_person("ann", "Ann")
    today = date.today()
    msop_store.create_project("Grid order", ann["id"], (today - timedelta(days=3)).isoformat(),
                              (today + timedelta(days=3)).isoformat(), at=today)
    out = drive_app(tmp_path, "ann", PASSWORD, """
      location.hash = '#/gantt';
      await sleep(2500);
      const kids = [...document.querySelector('.msop-g-lanes').children].map((n) => n.className);
      out = kids;
    """)
    grid_at = next(i for i, c in enumerate(out) if "msop-g-grid" in c)
    lanes = [i for i, c in enumerate(out) if "msop-g-lane" in c and "msop-g-axisrow" not in c]
    assert lanes and grid_at < min(lanes), out
