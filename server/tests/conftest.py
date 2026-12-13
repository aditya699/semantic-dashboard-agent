from __future__ import annotations

from pathlib import Path

import pytest

from app.core.config import CONFIG_DIR
from app.dashboards.store import DashboardStore
from app.semantic.layer import SemanticLayer
from app.warehouse.generate import build_warehouse

CUSTOMERS = 8_000  # small and quick; the stories are checked at full size by `cli eval`


@pytest.fixture(scope="session")
def warehouse(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("wh") / "warehouse.duckdb"
    build_warehouse(path, customers=CUSTOMERS, seed=5)
    return path


@pytest.fixture(scope="session")
def layer(warehouse) -> SemanticLayer:
    return SemanticLayer.from_files(
        CONFIG_DIR / "semantic_model.yaml", CONFIG_DIR / "users.yaml", warehouse
    )


@pytest.fixture
def store(tmp_path) -> DashboardStore:
    return DashboardStore(tmp_path / "dashboards")
