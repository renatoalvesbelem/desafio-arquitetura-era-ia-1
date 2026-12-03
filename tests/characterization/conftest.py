import json
import os
from pathlib import Path

import httpx
import pytest

BASE_URL = os.environ.get("HELPDESK_URL", "http://localhost:8000")
SNAPSHOTS = Path(__file__).parent / "snapshots"


@pytest.fixture(scope="session")
def api():
    # a sugestão leva ~16 s e o relatório de um dia ~10 s; 28 s fica abaixo dos 30 s da borda
    with httpx.Client(base_url=BASE_URL, timeout=28.0) as client:
        yield client


@pytest.fixture(scope="session")
def snapshot():
    def load(name: str):
        return json.loads((SNAPSHOTS / f"{name}.json").read_text(encoding="utf-8"))

    return load
