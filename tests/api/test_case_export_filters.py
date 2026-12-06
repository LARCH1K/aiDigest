from datetime import date
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from aidigest.services.cases import CaseService
from aidigest.services.catalog import CatalogService
from aidigest.store import MemoryStore, StoreData
from aidigest_api.routes import api_routes


@pytest.fixture
def case_api(make_case):
    cases = [
        make_case(id="start", title="Начало", first_seen=date(2026, 11, 5), updated=date(2026, 12, 1)),
        make_case(id="end", title="Конец", first_seen=date(2026, 11, 10), updated=date(2026, 12, 1)),
        make_case(id="earlier", title="Раньше", first_seen=date(2026, 11, 4), updated=date(2026, 11, 8)),
        make_case(id="later", title="Позже", first_seen=date(2026, 11, 11), updated=date(2026, 11, 11)),
        make_case(id="other", title="Другая отрасль", first_seen=date(2026, 11, 8),
                  updated=date(2026, 11, 8), industry="ЖКХ"),
    ]
    app = FastAPI()
    app.include_router(api_routes(CaseService(MemoryStore(StoreData(cases, set()))),
                                  CatalogService(Path("config")), Mock()))
    with TestClient(app) as client:
        yield client


@pytest.mark.parametrize(("dates", "expected"), [
    ({"created_from": "2026-11-05", "created_to": "2026-11-10"}, {"start", "end"}),
    ({"created_from": "2026-11-10"}, {"end", "later"}),
    ({"created_to": "2026-11-05"}, {"start", "earlier"}),
    ({"created_from": "2026-12-01"}, set()),
    ({"created_from": "2026-11-10", "created_to": "2026-11-05"}, set()),
])
def test_list_and_export_use_the_same_creation_period_and_industry(case_api, dates, expected):
    params = {**dates, "industry": "ТРАНСПОРТ", "metrics": "1"}
    listed = case_api.get("/api/cases", params=params)
    assert listed.status_code == 200
    result = listed.json()
    assert result["total"] == 5
    assert {row["id"] for row in result["cases"]} == expected

    exported = case_api.get("/api/export.xlsx", params=params)
    assert exported.status_code == 200
    workbook = load_workbook(BytesIO(exported.content))
    metric_ids = {row[0] for row in list(workbook["Показатели"].values)[1:]}
    titles = {row[7] for row in list(workbook["Кейсы"].values)[1:]}
    assert metric_ids == expected
    assert titles == {case["title"] for case in result["cases"]}


@pytest.mark.parametrize("endpoint", ["/api/cases", "/api/export.xlsx"])
def test_invalid_creation_date_is_rejected(case_api, endpoint):
    assert case_api.get(endpoint, params={"created_from": "2026-02-30"}).status_code == 422
