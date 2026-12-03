import os

import httpx
import pytest

BASE_URL = os.environ.get("HELPDESK_URL", "http://localhost:8000")
PROVIDER_ADMIN_URL = os.environ.get("PROVIDER_ADMIN_URL", "http://localhost:8090")


@pytest.fixture(scope="session")
def api():
    with httpx.Client(base_url=BASE_URL, timeout=60.0) as client:
        yield client


@pytest.fixture(scope="session")
def provider():
    with httpx.Client(base_url=PROVIDER_ADMIN_URL, timeout=10.0) as client:
        yield client


@pytest.fixture(autouse=True)
def reset_provider(provider):
    provider.post("/admin/reset")
    yield
    provider.post("/admin/reset")


@pytest.fixture
def fail(provider):
    def set_mode(mode: str, provider_name: str, model: str | None = None):
        body = {"provider": provider_name, "mode": mode}
        if model:
            body["model"] = model
        assert provider.post("/admin/failures", json=body).status_code == 200

    return set_mode


@pytest.fixture
def calls(provider):
    def listed(task: str | None = None) -> list[dict]:
        items = provider.get("/admin/calls", params={"last": 5000}).json()
        items = items["calls"] if isinstance(items, dict) else items
        items = [c for c in items if task is None or c["task"] == task]
        return list(reversed(items))  # da mais antiga para a mais recente

    return listed
