"""Shared helpers for test_msop_*.py. Fake people only."""

from app import msop_store

PASSWORD = "fake-password-1"


def make_person(handle, display_name="", password=PASSWORD,
                is_manager=False, is_admin=False):
    return msop_store.create_person(handle, display_name or handle.title(),
                                    password, is_manager=is_manager,
                                    is_admin=is_admin)


def sign_in(client, handle, password=PASSWORD):
    """Sign in through the real route. Returns the response."""
    return client.post("/api/msop/session",
                       json={"handle": handle, "password": password})
