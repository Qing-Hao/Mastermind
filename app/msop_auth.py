"""Our own sign-in: password hashing and session payloads. Pure, no I/O.

Decision 012: a username and password in the app, standard library only.
The cookie itself is sealed by QH's `auth.seal` / `auth.unseal`; this module
only decides what goes in it and when it expires.
"""

import hashlib
import hmac
import os
import secrets
import sys
import threading
import time
from datetime import datetime, timedelta

ALGORITHM = "pbkdf2_sha256"
ITERATIONS = 600_000
TEST_ITERATIONS = 1_000  # used only while pytest is loaded
MIN_PASSWORD_LENGTH = 10
SESSION_COOKIE = "msop_session"
SESSION_HOURS = 8

# A test-only switch so QH's own tests, which call routes with no session, keep
# running. It needs BOTH variables: pytest sets PYTEST_CURRENT_TEST, a live
# server never does. Never set it in `.env`.
ENV_AUTH_OFF = "MSOP_AUTH"
ENV_UNDER_PYTEST = "PYTEST_CURRENT_TEST"


def iteration_count(modules=None):
    """The one place the PBKDF2 cost is chosen. Fast only when pytest is loaded
    (same check as the auth switch); otherwise always ITERATIONS, and no
    environment variable can change it. Verifying reads the count from the stored hash."""
    modules = sys.modules if modules is None else modules
    return TEST_ITERATIONS if "pytest" in modules else ITERATIONS


def hash_password(password):
    salt = secrets.token_bytes(16)
    iterations = iteration_count()
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"{ALGORITHM}${iterations}${salt.hex()}${digest.hex()}"


def verify_password(password, stored):
    """True when `password` matches `stored`. Empty or malformed `stored` is False."""
    if not stored:
        return False
    try:
        algorithm, iterations, salt_hex, hash_hex = stored.split("$")
        if algorithm != ALGORITHM:
            return False
        expected = bytes.fromhex(hash_hex)
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                                     bytes.fromhex(salt_hex), int(iterations))
    except ValueError:
        return False
    return hmac.compare_digest(digest, expected)


def new_session(person_id, now, version=0):
    """The cookie payload: who, which session version, and when it ends (epoch
    seconds, as `auth.unseal` reads). A later version on the person's row ends it."""
    return {"pid": person_id, "ver": version,
            "exp": (now + timedelta(hours=SESSION_HOURS)).timestamp()}


def session_valid(session, now):
    if not isinstance(session, dict) or not isinstance(session.get("pid"), int):
        return False
    if not isinstance(session.get("ver"), int) or isinstance(session.get("ver"), bool):
        return False
    return now.timestamp() <= session.get("exp", 0)


def auth_switched_off(environ=None, modules=None):
    """True only inside pytest: the variables must be set AND pytest must be loaded,
    so a `.env` that sets both on a live server does nothing."""
    environ = os.environ if environ is None else environ
    modules = sys.modules if modules is None else modules
    return (environ.get(ENV_AUTH_OFF, "").strip().lower() == "off"
            and ENV_UNDER_PYTEST in environ and "pytest" in modules)


class SignInThrottle:
    """A small in-memory brake on password guessing (T-077 N3, T-079 N1). One worker, so
    process memory is enough (MSOP.md: one worker).

    `begin` is the only gate and runs under a lock: it checks the lock and counts the
    attempt in one step, before the slow password check, so parallel guesses cannot all
    pass before the first failure is written down. Five attempts for one handle from one
    client, or `client_limit` from one client, lock that key for `lock_seconds`. Counts
    forget attempts older than `window_seconds`, so typos spread over a day never add up
    to a lock. A refused attempt costs no password check. A success takes its own attempt
    back out and clears that handle's count."""

    handle_limit = 5
    client_limit = 20
    lock_seconds = 60
    window_seconds = 900

    def __init__(self):
        self.clock = time.monotonic
        self._mutex = threading.Lock()
        self.reset()

    def reset(self):
        self._attempts = {}
        self._locked_until = {}

    def _keys(self, handle, client):
        return (("h", (handle or "").strip().lower(), client), ("c", client))

    def begin(self, handle, client):
        """(wait_seconds, ticket). Wait 0 means go ahead, and the attempt is counted."""
        keys = self._keys(handle, client)
        with self._mutex:
            now = self.clock()
            waits = [self._locked_until.get(key, 0) - now for key in keys]
            if max(waits) > 0:
                return max(1, int(max(waits) + 0.999)), None
            locked = []
            for key, limit in zip(keys, (self.handle_limit, self.client_limit)):
                recent = [t for t in self._attempts.get(key, []) if now - t < self.window_seconds]
                recent.append(now)
                if len(recent) >= limit:
                    self._locked_until[key] = now + self.lock_seconds
                    locked.append(key)
                    recent = []
                self._attempts[key] = recent
            return 0, {"keys": keys, "at": now, "locked": locked}

    def succeeded(self, ticket):
        """The attempt was right: it is not a failure. Clears the handle's count."""
        if not ticket:
            return
        handle_key, client_key = ticket["keys"]
        with self._mutex:
            self._attempts.pop(handle_key, None)
            if handle_key in ticket["locked"]:
                self._locked_until.pop(handle_key, None)
            if client_key in ticket["locked"]:
                return   # the client lock stays: this attempt came at its limit
            recent = self._attempts.get(client_key, [])
            if ticket["at"] in recent:
                recent.remove(ticket["at"])


THROTTLE = SignInThrottle()
