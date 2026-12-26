import os
import sys
import tempfile
from pathlib import Path

# Must run before any app import: tests never touch the real database or outputs.
os.environ["FRAME_APP_DATA_DIR"] = tempfile.mkdtemp(prefix="frame_app_test_")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402


@pytest.fixture
def signed_in():
    """signed_in(role) -> a TestClient with its own account."""
    import uuid
    from fastapi.testclient import TestClient
    from app import main
    from app.api.team import COOKIE
    from app.core import accounts

    def make(role="admin"):
        user = accounts.create_user(f"{role}-{uuid.uuid4().hex[:8]}", role, role, "test-password", must_change=False)
        client = TestClient(main.app)  # without "with": the extraction thread is not started
        client.cookies.set(COOKIE, accounts.create_session(user["id"]))
        client.user = user
        return client
    return make
