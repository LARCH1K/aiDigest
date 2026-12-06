import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { Link, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { ApiError, apiGet } from "../api";
import { formatDate } from "../formatDate";
import type { CaseList, CaseRow, Level, Meta, Option } from "../types";
import { formatLabel } from "../formatLabel";

const selectFilters = [
  { name: "industry", label: "Отрасль", empty: "Все отрасли" },
  { name: "level", label: "Уровень", empty: "Все уровни" },
  { name: "status", label: "Подтверждение", empty: "Любое" },
  { name: "reliability", label: "Достоверность", empty: "Любая" },
  { name: "plan", label: "Показатель нацплана", empty: "Все показатели" },
] as const;
const dateFilters = [
  { name: "created_from", label: "Создан с" },
  { name: "created_to", label: "Создан по" },
] as const;
type FilterOptions = Record<(typeof selectFilters)[number]["name"], Option[]>;
type Sort = { index: number; direction: "ascending" | "descending" };
const valueFilters = ["q", ...selectFilters.map(({ name }) => name), ...dateFilters.map(({ name }) => name)] as const;
const warning = "Цифра не найдена в тексте статьи — проверьте по ссылке";
const levelClasses: Record<Level, string> = {
  мир: "level-world",
  "регионы РФ": "level-rf_regions",
  "Свердловская область": "level-sverdlovsk",
};
const reliabilityRanks = ["высокая", "средняя", "низкая"];
const columns: {
  label: string;
  width: string;
  value?: (row: CaseRow) => string;
  secondary?: (row: CaseRow) => string;
  title?: string;
}[] = [
  { label: "Кейс", width: "21%", value: (row) => row.title, secondary: (row) => row.organization ?? "" },
  { label: "Уровень", width: "12%", value: (row) => row.level },
  { label: "Показатели", width: "17%" },
  { label: "Стадия", width: "8%", value: (row) => row.stage },
  { label: "Статус", width: "13%", value: (row) => row.status_label },
  {
    label: "Достоверность",
    width: "11%",
    value: (row) => String(reliabilityRanks.includes(row.reliability ?? "")
      ? reliabilityRanks.indexOf(row.reliability ?? "") : reliabilityRanks.length),
    title: "Лучшая оценка среди источников кейса",
  },
  { label: "Создан", width: "9%", value: (row) => row.first_seen, title: "Дата первого добавления в реестр" },
  { label: "Обновлён", width: "9%", value: (row) => row.updated.slice(0, 10), title: "Дата обновления кейса" },
];
const collator = new Intl.Collator("ru", { numeric: true, sensitivity: "base" });

function queryFromAddress(search: URLSearchParams) {
  const query = new URLSearchParams();
  for (const key of valueFilters) {
    const value = search.get(key);
    const normalized = key === "industry" ? value?.trim().replace(/\s+/g, " ").toLowerCase().replace(/ё/g, "е") : value;
    if (normalized) query.set(key, normalized);
  }
  const metrics = search.get("metrics");
  if (metrics === "0" || metrics === "1") query.set("metrics", metrics);
  if (search.get("doubtful") === "1") query.set("doubtful", "1");
  return query;
}

function CasesFilters({ query, options }: { query: URLSearchParams; options: FilterOptions }) {
  const [, setSearch] = useSearchParams();

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const search = new URLSearchParams();
    for (const key of valueFilters) {
      const value = String(data.get(key) ?? "");
      if (value) search.set(key, value);
    }
    if (data.has("metrics")) search.set("metrics", "1");
    else if (query.has("metrics")) search.set("metrics", "0");
    if (data.has("doubtful")) search.set("doubtful", "1");
    setSearch(search);
  }

  return (
    <form className="filters card" aria-labelledby="case-filters" method="get" action="/" onSubmit={submit}>
      <h2 id="case-filters" className="filter-heading">Поиск и фильтры</h2>
      <label className="field field-grow">
        <span>Поиск</span>
        <input type="search" name="q" defaultValue={query.get("q") ?? ""}
          placeholder="Например: Екатеринбург, водоканал, чат-бот" />
      </label>
      {selectFilters.map(({ name, label, empty }) => {
        const current = query.get(name) ?? "";
        return (
          <label className="field" key={name}>
            <span>{label}</span>
            <select name={name} className={name === "plan" ? "plan-select" : undefined} defaultValue={current}>
              <option value="">{empty}</option>
              {current && !options[name].some(({ value }) => value === current) && (
                <option value={current}>{current} (устаревшее значение)</option>
              )}
              {options[name].map(({ value, label }) => <option key={value} value={value}>{formatLabel(label)}</option>)}
            </select>
          </label>
        );
      })}
      <div className="case-date-filters">
        {dateFilters.map(({ name, label }) => (
          <label className="field" key={name}>
            <span>{label}</span>
            <input type="date" name={name} defaultValue={query.get(name) ?? ""} max="9999-12-31" />
          </label>
        ))}
      </div>
      <div className="checks">
        <label className="check">
          <input type="checkbox" name="metrics" value="1" defaultChecked={query.get("metrics") === "1"} />
          {" "}Только с цифрами
        </label>
        <label className="check">
          <input type="checkbox" name="doubtful" value="1" defaultChecked={query.get("doubtful") === "1"} />
          {" "}Скрыть сомнительные
        </label>
      </div>
      <div className="filter-actions">
        <button className="btn btn-primary" type="submit">Показать</button>
        <Link className="btn btn-ghost" to="/" onClick={(event) => event.currentTarget.closest("form")?.reset()}>
          Сбросить
        </Link>
      </div>
    </form>
  );
}

function MetricsCell({ row, indicators }: { row: CaseRow; indicators: Option[] }) {
  const [expanded, setExpanded] = useState(false);
  const metrics = row.metrics.map(({ name, before, after, change, quote_verified }, index) => {
    const value = before && after ? `${before} → ${after}` : change || after || before;
    return (
      <li key={index}>
        {name}{value && ` · ${value}`}
        {value && !quote_verified && <> <span className="warn-mark" title={warning}>⚠</span></>}
      </li>
    );
  });
  const indicatorIds = new Set(row.plan_links.map(({ indicator_id }) => indicator_id));
  const links = [...indicatorIds].map((id) => (
    <li className="case-plan" key={id}>
      <span className="tag">Нацплан</span> {indicators.find(({ value }) => value === id)?.label ?? id}
    </li>
  ));
  const lines = [...metrics, ...links];
  const remaining = lines.length - 3;
  return (
    <td className="case-metrics" role="cell">
      <span className="registry-field-label">Показатели</span>
      {lines.length > 0
        ? <ul>{expanded ? lines : lines.slice(0, 3)}</ul>
        : "—"}
      {remaining > 0 && (
        <button type="button" className="metrics-toggle" aria-expanded={expanded}
          onClick={() => setExpanded(!expanded)}>
          {expanded ? "Свернуть" : `Ещё ${remaining}`}
        </button>
      )}
    </td>
  );
}

function CasesTable({ rows, indicators }: { rows: CaseRow[]; indicators: Option[] }) {
  const { pathname, search, hash, state } = useLocation();
  const navigate = useNavigate();
  const sorts: Sort[] = state?.casesSorts ?? [];
  const primary = sorts[0];
  // При равенстве сохраняем порядок, заданный предыдущими сортировками.
  const sorted = [...rows];
  for (const { index, direction } of [...sorts].reverse()) {
    const column = columns[index];
    if (!column) continue;
    const { value, secondary } = column;
    if (!value) continue;
    const sign = direction === "ascending" ? 1 : -1;
    sorted.sort((a, b) => {
      const comparison = collator.compare(value(a), value(b));
      return sign * (comparison || (secondary ? collator.compare(secondary(a), secondary(b)) : 0));
    });
  }

  function setSorts(next: Sort[]) {
    navigate({ pathname, search, hash }, {
      replace: true,
      preventScrollReset: true,
      state: { casesSorts: next },
    });
  }

  function sortBy(index: number, direction: Sort["direction"] = primary?.index === index && primary.direction === "ascending"
    ? "descending" : "ascending") {
    setSorts([{ index, direction }, ...sorts.filter((sort) => sort.index !== index)]);
  }

  return (
    <>
      <label className="field registry-sort">
        <span>Сортировка</span>
        <select value={primary ? `${primary.index}:${primary.direction}` : ""} onChange={(event) => {
          if (!event.target.value) {
            setSorts([]);
            return;
          }
          const [index, direction] = event.target.value.split(":");
          sortBy(Number(index), direction === "descending" ? "descending" : "ascending");
        }}>
          <option value="">По умолчанию</option>
          {columns.map(({ label, value }, index) => value && (
            <optgroup key={label} label={label}>
              <option value={`${index}:ascending`}>{label} ↑</option>
              <option value={`${index}:descending`}>{label} ↓</option>
            </optgroup>
          ))}
        </select>
      </label>
      <div className="table-wrap card registry-table" tabIndex={0} role="region" aria-label="Таблица кейсов">
        <table className="table sortable" role="table">
          <colgroup>{columns.map(({ label, width }) => <col key={label} style={{ width }} />)}</colgroup>
          <thead>
            <tr>
              {columns.map(({ label, value, title }, index) => value ? (
                <th key={label} scope="col" data-sort="text" tabIndex={0} title={title ?? "Сортировать"}
                  aria-sort={primary?.index === index ? primary.direction : undefined}
                  onClick={() => sortBy(index)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" || event.key === " ") {
                      event.preventDefault();
                      sortBy(index);
                    }
                  }}>
                  {label}
                </th>
              ) : <th key={label} scope="col">{label}</th>)}
            </tr>
          </thead>
          <tbody role="rowgroup">
            {sorted.map((row) => (
              <tr key={row.id} role="row">
                <td className="case-title" role="cell">
                  <Link to={`/case/${encodeURIComponent(row.id)}`} state={{ casesSearch: search }}>{row.title}</Link>
                  {row.organization && <small>{row.organization}</small>}
                </td>
                <td role="cell">
                  <span className="registry-field-label">Уровень</span>
                  <span className={`level ${levelClasses[row.level]}`}>{formatLabel(row.level)}</span>
                </td>
                <MetricsCell row={row} indicators={indicators} />
                <td role="cell">
                  <span className="registry-field-label">Стадия</span>
                  {formatLabel(row.stage)}
                </td>
                <td role="cell">
                  <span className="registry-field-label">Статус</span>
                  <span className={`pill pill-${row.status_class}`}>{formatLabel(row.status_label)}</span>
                </td>
                <td role="cell">
                  <span className="registry-field-label">Достоверность</span>
                  <span className={`pill pill-${row.reliability_class}`}>{formatLabel(row.reliability_label)}</span>
                </td>
                <td className="case-date" role="cell">
                  <span className="registry-field-label">Создан</span>
                  <time dateTime={row.first_seen}>{formatDate(row.first_seen)}</time>
                </td>
                <td className="case-date" role="cell">
                  <span className="registry-field-label">Обновлён</span>
                  <time dateTime={row.updated}>{formatDate(row.updated)}</time>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="hint"><span className="registry-sort-hint">Клик по заголовку колонки сортирует таблицу. </span>
        ⚠ — цифру не удалось найти в тексте статьи.</p>
    </>
  );
}

function NoMatches() {
  return (
    <div className="empty card">
      <h2>Ничего не нашлось</h2>
      <p className="muted">Попробуйте убрать часть фильтров или <Link to="/">сбросить</Link> их.</p>
    </div>
  );
}

function CasesResults({ query, unmatched, validateOnServer, onValidated, indicators }: {
  query: string;
  unmatched: boolean;
  validateOnServer: boolean;
  onValidated: (query: string) => void;
  indicators: Option[];
}) {
  const [data, setData] = useState<CaseList>();
  const [failure, setFailure] = useState<"unmatched" | "error">();

  useEffect(() => {
    let active = true;
    apiGet<CaseList>(`/api/cases?${query}`).then(
      (result) => {
        if (!active) return;
        setData(result);
        if (validateOnServer) onValidated(query);
      },
      (error: unknown) => {
        if (!active) return;
        const invalidFilters = validateOnServer && error instanceof ApiError && error.status === 422;
        setFailure(invalidFilters ? "unmatched" : "error");
      },
    );
    return () => { active = false; };
  }, [query, validateOnServer, onValidated]);

  if (failure === "unmatched") return <NoMatches />;
  if (failure === "error") return <p className="notice notice-bad" role="alert">Не удалось загрузить кейсы.</p>;
  if (!data) return <p className="muted" role="status">Загрузка кейсов…</p>;

  const { total, updated } = data;
  const cases = unmatched ? [] : data.cases;
  return (
    <>
      <p className="summary" role="status">
        <b>Найдено {cases.length} из {total}</b>
        {updated && <>
          <span className="dot">·</span> база обновлена{" "}
          {formatDate(updated)} {updated.slice(11, 16)}
        </>}
      </p>
      {total === 0 ? (
        <div className="empty card">
          <h2>Кейсов пока нет</h2>
          <p className="muted">Запустите сбор на странице <Link to="/run">«Запуск сбора»</Link> — через несколько минут здесь появятся кейсы.</p>
        </div>
      ) : cases.length === 0 ? (
        <NoMatches />
      ) : <CasesTable rows={cases} indicators={indicators} />}
    </>
  );
}

export function Cases() {
  const [search] = useSearchParams();
  const location = useLocation();
  const query = queryFromAddress(search);
  const [meta, setMeta] = useState<Meta>();
  const [metaFailed, setMetaFailed] = useState(false);
  const [validatedQuery, setValidatedQuery] = useState<string>();
  const options: FilterOptions | undefined = meta && {
    industry: meta.industries,
    level: meta.levels.map((level) => ({ value: level, label: level })),
    status: meta.statuses,
    reliability: meta.reliability,
    plan: meta.plan_indicators.map(({ value, label }) => ({ value, label: `${value}. ${label}` })),
  };
  const needsOptions = selectFilters.some(({ name }) => query.has(name));
  const apiQuery = new URLSearchParams(query);
  let unmatched = false;
  for (const { name } of dateFilters) {
    const value = query.get(name);
    if (value && (value.length !== 10 || value.startsWith("0000") || !formatDate(value))) {
      apiQuery.delete(name);
      unmatched = true;
    }
  }
  if (options) {
    for (const { name } of selectFilters) {
      const current = query.get(name);
      if (current && !options[name].some(({ value }) => value === current)) {
        apiQuery.delete(name);
        unmatched = true;
      }
    }
  }
  const requestQuery = apiQuery.toString();
  const exportDisabled = unmatched || (!options && needsOptions && validatedQuery !== requestQuery);
  const exportUrl = requestQuery ? `/api/export.xlsx?${requestQuery}` : "/api/export.xlsx";

  useEffect(() => {
    let active = true;
    apiGet<Meta>("/api/meta").then(
      (result) => { if (active) setMeta(result); },
      () => { if (active) setMetaFailed(true); },
    );
    return () => { active = false; };
  }, []);

  return (
    <>
      <section className="hero">
        <div>
          <h1>Кейсы внедрения ИИ</h1>
          <p className="muted">Реестр проектов в мире, регионах России и Свердловской области.</p>
        </div>
        {exportDisabled
          ? <button className="btn btn-ghost" type="button" disabled>Выгрузить в Excel</button>
          : <a className="btn btn-ghost" href={exportUrl} title="Выгрузить кейсы по применённым фильтрам">Выгрузить в Excel</a>}
      </section>
      {options && <CasesFilters key={`filters:${location.search}`} query={query} options={options} />}
      {metaFailed && <p className="notice notice-bad" role="alert">Не удалось загрузить варианты фильтров.</p>}
      {options || !needsOptions || metaFailed ? (
        <CasesResults
          key={`results:${requestQuery}`}
          query={requestQuery}
          unmatched={unmatched}
          validateOnServer={metaFailed && needsOptions}
          onValidated={setValidatedQuery}
          indicators={meta?.plan_indicators ?? []}
        />
      ) : <p className="muted" role="status">Загрузка кейсов…</p>}
    </>
  );
}
