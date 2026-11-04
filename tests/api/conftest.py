import pytest
from fastapi.testclient import TestClient

from api.mock_platform.config import Settings
from api.mock_platform.main import create_app

TOKEN = "test-token"


@pytest.fixture
def client() -> TestClient:
    app = create_app(Settings(api_token=TOKEN, database_url="sqlite://"))
    with TestClient(app) as c:
        c.headers["Authorization"] = f"Bearer {TOKEN}"
        yield c


@pytest.fixture
def anon_client(client: TestClient) -> TestClient:
    """Same app, no credentials."""
    client.headers.pop("Authorization")
    return client
