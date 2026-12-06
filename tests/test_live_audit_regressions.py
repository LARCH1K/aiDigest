import json
from datetime import date

import pytest

from aidigest.confirm import confirm_case
from aidigest.dedup import find_duplicate, merge_into
from aidigest.models import Article, ConfirmationStatus, PlanLink
from aidigest.national_plan import classify_plan, supports_indicator
from fakes import FakeLLM, FakeSearch


@pytest.mark.parametrize(("quote", "matches"), [
    ("ИИ формирует цифровые профили пациентов на основе электронных медицинских карт.", True),
    ("ИИ анализирует электронные медицинские карты для поиска дублирующихся записей.", False),
])
def test_new_medical_plan_link_requires_evidence_of_patient_profile(make_case, make_source, quote, matches):
    url = "https://example.org/medicine"
    case = make_case(metrics=[], sources=[make_source(url)])
    article = Article(url=url, domain="example.org", title="Медицина", text=quote)
    llm = FakeLLM([{"links": [{"indicator_id": "Медицина 1.1", "evidence_type": "patient_profile",
                             "source_url": url, "quote": quote, "explanation": "ИИ формирует профиль."}]},
                   {"confirmed": []}])
    classify_plan(case, llm, [article])
    assert [link.indicator_id for link in case.plan_links] == (["Медицина 1.1"] if matches else [])


@pytest.mark.parametrize(("indicator_id", "quote"), [
    ("Тарифные заявки", "Тарифные заявки обрабатываются с помощью ИИ."),
    ("Документооборот 4.1", "В системе электронного документооборота документы обрабатываются с помощью ИИ."),
    ("Кадастровый учёт", "На учет автоматически поставлены ранее не зарегистрированные объекты капитального "
     "строительства, выявленные ИИ по ортофотопланам."),
    ("Налог на сельхозземли", "Неиспользуемые сельхозземли автоматически переведены с пониженной ставки "
     "на базовую (1,5%) налоговую ставку с помощью ИИ."),
])
def test_new_indicators_accept_supported_wording(indicator_id, quote):
    assert supports_indicator(indicator_id, quote)


@pytest.mark.parametrize(("indicator", "evidence_type", "quote"), [
    ("1.2", "reply_drafts", "Губернатор сообщил, что ИИ адаптирует работу городских светофоров."),
    ("3.3", "daily_document_use", "С помощью ИИ-сервиса «ГосПромпт» за год подготовили 27 тысяч документов."),
    ("3.2", "document_index", "ИИ помог проверить 687 актов исполнительной документации."),
    ("2.3", "all_incoming_calls", "ИИ обрабатывает все входящие данные системы видеонаблюдения."),
])
def test_literal_but_irrelevant_plan_quote_does_not_create_link(make_case, make_source, indicator, evidence_type, quote):
    url = "https://example.org/news"
    case = make_case(metrics=[], sources=[make_source(url)])
    article = Article(url=url, domain="example.org", title="Новости", text=quote)
    llm = FakeLLM([{"links": [{"indicator_id": indicator, "evidence_type": evidence_type,
                              "source_url": url, "quote": quote, "explanation": "ИИ применяют в процессе."}]},
                   {"confirmed": []}])

    classify_plan(case, llm, [article])

    assert case.plan_links == []


@pytest.mark.parametrize(("confirmed", "expected"), [([0], True), ([], False)])
def test_plan_accepts_only_verified_semantic_match(make_case, make_source, confirmed, expected):
    from aidigest.store import _restore_case

    url = "https://example.org/replies"
    quote = ("Нейросеть составляет письма в ответ на заявления жителей. "
             "Сотрудники вычитывают письма и отправляют их заявителям.")
    case = make_case(title="Нейросеть в службе работы с заявлениями", metrics=[], sources=[make_source(url)])
    article = Article(url=url, domain="example.org", title=case.title, text=quote)
    llm = FakeLLM([{"links": [{"indicator_id": "1.2",
                              "source_url": url, "quote": quote,
                              "explanation": "Служба получает черновики писем. Это соответствует показателю 1.2."}]},
                   {"confirmed": confirmed}])
    assert not supports_indicator("1.2", quote)

    classify_plan(case, llm, [article])
    restored = _restore_case(case.model_dump(mode="json"))

    assert llm.calls == 2
    assert [link.quote for link in restored.plan_links] == ([quote] if expected else [])
    assert all(not link.explanation for link in restored.plan_links)
    assert restored.plan_input == case.plan_input


def test_semantic_review_sees_source_context_of_a_planned_rollout(make_case, make_source):
    url = "https://example.org/planned"
    quote = "Нейросеть составляет письма в ответ на заявления жителей и передаёт их сотрудникам."
    source = f"В следующем году планируется пилот. В сценарии пилота: {quote}"
    case = make_case(title="Нейросеть для писем заявителям", metrics=[], sources=[make_source(url)])
    article = Article(url=url, domain="example.org", title=case.title, text=source)

    def reply(system, user):
        if system.startswith("Соотнеси"):
            return {"links": [{"indicator_id": "1.2", "source_url": url, "quote": quote}]}
        assert json.loads(user)["источники"][url] == [source]
        return {"confirmed": []}

    classify_plan(case, FakeLLM(reply), [article])
    assert case.plan_links == []


def test_reclassification_replaces_old_links_for_covered_source(make_case, make_source):
    url = "https://example.org/news"
    case = make_case(metrics=[], sources=[make_source(url)], plan_links=[
        PlanLink(indicator_id="1.2", source_url=url, quote="старая цитата", explanation="старая связь")])
    article = Article(url=url, domain="example.org", title="Транспорт", text="ИИ управляет светофорами города.")

    classify_plan(case, FakeLLM([{"links": []}]), [article])

    assert case.plan_links == []


def test_same_region_does_not_merge_transport_and_medical_projects(make_case):
    common = {"region": "Пензенская область", "organization": "Правительство Пензенской области"}
    transport = make_case(id="transport", industry="транспорт", title="Адаптивные светофоры", **common)
    medicine = make_case(id="health", industry="здравоохранение", title="Анализ электронных медкарт", **common)

    assert find_duplicate(medicine, [transport], FakeLLM([{"duplicate_id": "transport"}])) is None


def test_identical_numbers_on_two_domains_do_not_confirm_during_merge(make_case, make_metric, make_source):
    first = make_case(metrics=[make_metric()], sources=[make_source()])
    url = "https://another.example/news"
    second = make_case(metrics=[make_metric(source_url=url)], sources=[make_source(url)])

    merge_into(first, second, date(2026, 11, 27))

    assert [source.url for source in first.sources] == [first.metrics[0].source_url, url]
    assert first.metrics[0].confirmed_by == []
    assert first.confirmation_status == ConfirmationStatus.SINGLE


def test_repeated_governor_statement_is_not_independent_evidence(make_case, make_metric, registry):
    metric = make_metric(name="доля жителей", before=None, after="34%", change=None,
                         quote="По словам губернатора, у 34% жителей выявлены факторы риска.")
    case = make_case(region="Пензенская область", metrics=[metric])
    text = "На прямой линии губернатор Пензенской области сообщил, что у 34% жителей выявлены факторы риска."
    article = Article(url="https://second.example/interview", domain="second.example", title="Прямая линия", text=text)
    llm = FakeLLM([{"matches": [{"metric_index": 0, "url": article.url, "agrees": True, "quote": text,
                                 "basis_quote": text, "independent": True}]}])

    confirm_case(case, FakeSearch(lambda **_: [article]), llm, registry, date(2026, 11, 27), 5)

    assert metric.confirmed_by == []
    assert case.confirmation_status == ConfirmationStatus.SINGLE


def test_independent_measurement_keeps_the_cited_evidence(make_case, make_metric, registry):
    case = make_case(metrics=[make_metric()])
    basis = "Исследователи университета самостоятельно измерили время на перекрёстке."
    quote = "По данным замеров время в пробках сократилось с 13 до 5 минут."
    article = Article(url="https://university.example/study", domain="university.example", title="Замеры",
                      text=f"{basis} {quote}")
    llm = FakeLLM([{"matches": [{"metric_index": 0, "url": article.url, "agrees": True, "quote": quote,
                                 "basis_quote": basis, "independent": True}]}])

    confirm_case(case, FakeSearch(lambda **_: [article]), llm, registry, date(2026, 11, 27), 5)

    assert case.confirmation_status == ConfirmationStatus.CONFIRMED
    evidence = case.metrics[0].confirmation_evidence[0]
    assert (evidence.source_url, evidence.quote, evidence.basis_quote) == (article.url, quote, basis)


def test_regular_collection_does_not_extract_an_old_article(registry, case_store):
    from aidigest.budget import CreditBudget
    from aidigest.config import QuerySpec, Settings
    from aidigest.models import Level
    from aidigest.pipeline import Deps, run_cycle

    old = Article(url="https://example.org/2024/02/36414", domain="example.org", title="Формы госуслуг",
                  text="Министерство представило интерактивные формы заявлений.")
    budget = CreditBudget(10)
    llm = FakeLLM([{"cases": []}])
    query = QuerySpec(level=Level.SVERDLOVSK, text="Госуслуги", use_registry_domains=False)
    deps = Deps(FakeSearch(lambda **_: [old], budget=budget), llm, registry, case_store, [query], Settings(), budget)

    report = run_cycle(deps, {Level.SVERDLOVSK}, date(2026, 11, 27))

    assert (report.articles_processed, report.as_rows()["Статей вне окна свежести"], llm.calls) == (0, 1, 0)
    assert old.url not in case_store.load().processed_urls
