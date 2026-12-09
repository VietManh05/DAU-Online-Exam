"""Helpers for TCP tests that use the seeded default accounts."""

from common.protocol import ACTIONS
from client.socket_client import ClientError


def login_test(client, username: str, password: str = "123456"):
    """Log in and complete the seeded account's required first password change."""
    test_password = f"test-{username}-pass"
    try:
        result = client.login(username, password)
    except ClientError:
        # A prior login in this test may already have changed the seeded password.
        if password != "123456":
            raise
        result = client.login(username, test_password)
    if password == "123456" and result.get("must_change_password"):
        client.request(
            ACTIONS.CHANGE_PASSWORD,
            {"old_password": password, "new_password": test_password},
        )
    return result
