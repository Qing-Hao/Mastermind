# Present so pytest puts the repo root on sys.path and `import app` resolves.
#
# Also: QH's own tests call routes with no session. For them only, MSOP_AUTH=off
# lets our session middleware stand aside. It never applies to test_msop_*.py,
# and the middleware ignores it outside pytest (see app/msop_auth.py).

import pytest


@pytest.fixture(autouse=True)
def _msop_auth_off_for_qh_tests(request, monkeypatch):
    if not request.module.__name__.startswith("test_msop_"):
        monkeypatch.setenv("MSOP_AUTH", "off")


@pytest.fixture(autouse=True)
def _no_ambient_db_path(monkeypatch):
    # A developer's MSOP_DB_PATH must never redirect the suite (T-058).
    monkeypatch.delenv("MSOP_DB_PATH", raising=False)


@pytest.fixture(autouse=True)
def _fresh_sign_in_throttle():
    # The sign-in throttle (T-077 N3) lives in process memory; no test inherits another's.
    from app import msop_auth
    msop_auth.THROTTLE.reset()
