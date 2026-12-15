"""T-099 nits N1 to N3: comment edits and deletes that race with someone else, in a browser.
The other person's change is made straight in the store, with no announcement, so the page
learns of it only from its own refused write. Fake people only; the script polls, never sleeps."""

from datetime import date

import pytest

from app import main, msop_store
from msop_browser import drive_app
from msop_helpers import PASSWORD
from test_msop_t085 import client, world, project_with   # noqa: F401

@pytest.fixture(autouse=True)
def nobody_is_told(monkeypatch):
    """The other person's change must reach this page only through its own refused write."""
    monkeypatch.setattr(main, "announce", lambda message: None)


HELPERS = """
  const q = (s) => document.querySelector(s);
  const qa = (s) => [...document.querySelectorAll(s)];
  const until = async (fn, tries = 80, gap = 100) => {
    for (let i = 0; i < tries; i++) {
      let v = null; try { v = fn(); } catch (_) { v = null; }
      if (v) return v;
      await fetch('/api/msop/me');       // a pending fetch holds the page's virtual clock
      await sleep(gap);
    }
    return null;
  };
  const byText = (scope, t) => [...scope.querySelectorAll('button')].find((b) => b.textContent.trim() === t);
  const comment = (i) => qa('.msop-comment')[i];
  await until(() => comment(0));
"""


def test_after_a_409_cancel_shows_the_current_comment_and_the_next_save_goes_through(client, world, tmp_path):
    p = project_with(world)
    c = msop_store.add_comment(p["id"], world["ann"], "First", at=date.today())
    out = drive_app(tmp_path, "ann", PASSWORD, HELPERS + """
      comment(0).querySelector('button[aria-label="Edit your comment"]').click();
      await until(() => comment(0).querySelector('textarea'));
      window.__other = await fetch('/api/msop/comments/__ID__', {method: 'PUT',
        headers: {'Content-Type': 'application/json'}, body: JSON.stringify({body: 'Second', base: 'First'})});
      // the same author in another tab: the page's own copy is now old
      comment(0).querySelector('textarea').value = 'Third';
      byText(comment(0), 'Save').click();
      const refused = await until(() => comment(0).querySelector('.msop-error').textContent);
      byText(comment(0), 'Cancel').click();
      const shown = await until(() => comment(0).textContent.includes('Second'));
      comment(0).querySelector('button[aria-label="Edit your comment"]').click();
      await until(() => comment(0).querySelector('textarea'));
      comment(0).querySelector('textarea').value = 'Fourth';
      byText(comment(0), 'Save').click();
      const saved = await until(() => comment(0).textContent.includes('Fourth'));
      out = {refused: !!refused, shown: !!shown, saved: !!saved, error: comment(0).querySelector('.msop-error').textContent};
    """.replace("__ID__", str(c["id"])), hash_=f"#/project/{p['id']}")
    assert out == {"refused": True, "shown": True, "saved": True, "error": ""}, out


def test_a_comment_deleted_while_being_edited_keeps_the_box_and_the_text(client, world, tmp_path):
    p = project_with(world)
    c = msop_store.add_comment(p["id"], world["ann"], "First", at=date.today())
    msop_store.add_comment(p["id"], world["ann"], "Second", at=date.today())
    out = drive_app(tmp_path, "ann", PASSWORD, HELPERS + """
      comment(0).querySelector('button[aria-label="Edit your comment"]').click();
      await until(() => comment(0).querySelector('textarea'));
      comment(0).querySelector('textarea').value = 'My new wording';
      await fetch('/api/msop/comments/__ID__', {method: 'DELETE'});
      byText(comment(0), 'Save').click();
      const message = await until(() => comment(0) && comment(0).querySelector('.msop-error') && comment(0).querySelector('.msop-error').textContent);
      const box = comment(0) && comment(0).querySelector('textarea');
      const during = {message, kept: box ? box.value : null, count: qa('.msop-comment').length};
      byText(comment(0), 'Cancel').click();
      const gone = await until(() => qa('.msop-comment').length === 1);
      out = {during, gone: !!gone, left: comment(0).textContent.includes('Second')};
    """.replace("__ID__", str(c["id"])), hash_=f"#/project/{p['id']}")
    assert out["during"] == {"message": "This comment was deleted. Your text is kept so you can copy it.",
                             "kept": "My new wording", "count": 2}, out
    assert out["gone"] is True and out["left"] is True, out


def test_deleting_a_comment_someone_already_deleted_counts_as_done(client, world, tmp_path):
    p = project_with(world, "ben")
    c = msop_store.add_comment(p["id"], world["ben"], "Gone soon", at=date.today())
    msop_store.add_comment(p["id"], world["ben"], "Stays", at=date.today())
    out = drive_app(tmp_path, "kx", PASSWORD, HELPERS + """
      byText(comment(0), 'Delete').click();
      await until(() => byText(q('.msop-overlay'), 'Delete comment'));
      // the author deletes it first (as the supervisor's own session here), then the dialog confirms
      await fetch('/api/msop/comments/__ID__', {method: 'DELETE'});
      byText(q('.msop-overlay'), 'Delete comment').click();
      const closed = await until(() => !q('.msop-overlay'));
      const left = await until(() => qa('.msop-comment').length === 1);
      out = {closed: !!closed, left: !!left, still: qa('.msop-comment').map((n) => n.textContent.slice(0, 5))};
    """.replace("__ID__", str(c["id"])), hash_=f"#/project/{p['id']}")
    assert out["closed"] is True and out["left"] is True, out
