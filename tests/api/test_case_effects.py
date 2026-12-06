from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from aidigest.models import Case, Level, Methodology, QualitativeEvidence
from aidigest.services.cases import CaseService
from aidigest.services.catalog import CatalogService
from aidigest.store import MemoryStore, StoreData
from aidigest_api.routes import api_routes

INDICATOR_ID = "1.2"
LINK = {
    "indicator_id": INDICATOR_ID,
    "explanation": "ИИ готовит проекты ответов на обращения.",
    "source_url": "https://gubernia74.ru/news/1",
    "quote": "ИИ составляет проекты ответов на обращения граждан",
}


@pytest.fixture
def effects_client(make_case, make_metric):
    matching = make_case(id="matching", updated=date(2026, 11, 4), metrics=[
        make_metric(criterion="скорость"),
        make_metric(criterion="скорость"),
        make_metric(criterion="скорость"),
        make_metric(name="доля ошибок", criterion="качество", quote_verified=False),
    ])
    without_metrics = make_case(id="only_plan", metrics=[])
    medical_case = make_case(id="only_criterion", level=Level.SVERDLOVSK, industry="ЖКХ",
                             metrics=[make_metric(criterion="качество")])
    liverpool = make_case(id="liverpool", level=Level.WORLD, country="Великобритания", region=None,
                          methodology=Methodology.M1, title="Кейс Ливерпуля", metrics=[], qualitative_evidence=[
                              QualitativeEvidence(criterion="сопутствующие риски", fact="Ответ проверяет сотрудник.",
                                                  source_url="https://example.org/liverpool",
                                                  quote="A caseworker checks every suggested response."),
                          ])
    data = StoreData(cases=[
        Case.model_validate({**matching.model_dump(), "plan_links": [LINK], "plan_input": "fingerprint"}),
        Case.model_validate({**without_metrics.model_dump(), "plan_links": [LINK]}),
        Case.model_validate({**medical_case.model_dump(), "plan_links": [{
            **LINK, "indicator_id": "Медицина 1.1", "explanation": "ИИ формирует профиль пациента.",
            "quote": "ИИ формирует цифровые профили пациентов на основе электронных медицинских карт.",
        }]}),
        liverpool,
    ])
    app = FastAPI()
    app.include_router(api_routes(CaseService(MemoryStore(data)), CatalogService(Path("config")), SimpleNamespace()))
    return TestClient(app)


def test_meta_exposes_effect_and_plan_options(effects_client):
    meta = effects_client.get("/api/meta").json()
    assert {"value": "скорость", "label": "Скорость"} in meta["criteria"]
    assert {"value": "ROI", "label": "ROI"} in meta["criteria"]
    option = next(option for option in meta["plan_indicators"] if option["value"] == INDICATOR_ID)
    assert option == {"value": INDICATOR_ID,
                      "label": "Доля обращений, проекты ответов на которые сформированы с использованием ИИ"}


def test_list_and_detail_expose_all_metrics_and_plan_evidence(effects_client):
    case = next(row for row in effects_client.get("/api/cases").json()["cases"] if row["id"] == "matching")
    detail = effects_client.get("/api/cases/matching").json()
    assert case["updated"] == detail["updated"] == "2026-11-04"
    assert case["first_seen"] == "2026-11-01"
    assert case["headline"] == "время в пробках: 13 мин → 5 мин"
    assert case["headline_unverified"] is False
    assert case["status"] == "один_источник"
    assert case["status_label"] == detail["status_label"] == "без независимого подтверждения"
    assert case["metrics"] == detail["metrics"]
    assert len(case["metrics"]) == 4
    assert case["metrics"][3]["name"] == "доля ошибок"
    assert case["metrics"][3]["quote_verified"] is False
    assert case["plan_links"] == detail["plan_links"] == [LINK]
    assert "plan_input" not in detail
    schemas = effects_client.get("/openapi.json").json()["components"]["schemas"]
    assert "plan_input" not in schemas["CaseDetail"]["properties"]


@pytest.mark.parametrize(("params", "expected"), [
    ({}, {"matching", "only_criterion", "only_plan", "liverpool"}),
    ({"metrics": "0"}, {"matching", "only_criterion", "only_plan", "liverpool"}),
    ({"metrics": "1"}, {"matching", "only_criterion"}),
    ({"criterion": "сопутствующие риски"}, {"liverpool"}),
    ({"criterion": "сопутствующие риски", "metrics": "1"}, set()),
    ({"criterion": "скорость"}, {"matching"}),
    ({"criterion": "качество"}, {"matching", "only_criterion"}),
    ({"criterion": "качество", "level": "Свердловская область"}, {"only_criterion"}),
    ({"criterion": "качество", "industry": " жкх "}, {"only_criterion"}),
    ({"plan": INDICATOR_ID, "industry": "жкх"}, set()),
    ({"criterion": "качество", "plan": INDICATOR_ID}, {"matching"}),
    ({"criterion": "качество", "plan": INDICATOR_ID, "level": "Свердловская область"}, set()),
    ({"plan": INDICATOR_ID}, {"matching", "only_plan"}),
    ({"plan": "Медицина 1.1"}, {"only_criterion"}),
    ({"plan": INDICATOR_ID, "metrics": "0"}, {"matching", "only_plan"}),
    ({"plan": INDICATOR_ID, "metrics": "1"}, {"matching"}),
])
def test_effect_filters_combine_with_each_other_and_existing_filters(effects_client, params, expected):
    response = effects_client.get("/api/cases", params=params)
    assert response.status_code == 200
    assert {row["id"] for row in response.json()["cases"]} == expected


@pytest.mark.parametrize("params", [{"criterion": "неизвестный"}, {"plan": "ai-spending"}])
def test_unknown_effect_filters_are_rejected(effects_client, params):
    response = effects_client.get("/api/cases", params=params)
    assert response.status_code == 422
