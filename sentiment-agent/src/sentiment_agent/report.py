"""Publish an offline exchange report and a single data source for the dashboard."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from .config import ROOT, WINDOW_DAYS
from .ingest.social import SOURCES
from .models.research import sample, summarize_text
from .prepare.dataset import KEY, METRICS

NAMES = {
    "moomoo": "Moomoo",
    "lihkg": "LIHKG",
    "naver": "Naver Finance",
    "daum": "Daum Finance",
    "exa": "Exa news",
    "telegram": "Telegram",
}
SORTS = {
    "Social mentions": "mentions",
    "Sentiment": "tone",
    "Direction": "forecast_return",
    "Ticker": "code",
}


def rank(rows, by="Social mentions", ascending=False):
    col = SORTS[by]
    return rows.sort_values(
        [col, "code"], ascending=[ascending, True], na_position="last"
    ).reset_index(drop=True)


def current_positions(rows, now):
    rows = rows.copy()
    stale = pd.to_datetime(rows.target_close_utc, utc=True).le(now)
    rows.loc[stale, "position"] = "Withheld"
    rows.loc[stale, "reason"] = "Target session has closed"
    return rows


def collect(root, as_of, forecasts):
    folder = root / "reports"
    data = root / "data/processed"

    def read(name):
        return pd.read_csv(folder / f"{name}.csv", dtype={"code": str})

    signals = read("signals_latest")
    prices = (
        pd.read_parquet(data / "prices.parquet")
        .sort_values("session")
        .groupby(KEY)
        .tail(1)
    )
    signals = signals.merge(
        prices[[*KEY, "source", "reference_close"]].rename(
            columns={"reference_close": "alternate_close", "source": "price_source"}
        ),
        on=KEY,
        validate="one_to_one",
    )
    items = sample(pd.read_parquet(data / "sentiment/items.parquet"), as_of)
    coverage = read("social_coverage").set_index([*KEY, "source"])
    test = read("walk_forward")
    lookup = {(r["exchange"], r["code"], r["target_session"]): r for r in forecasts}
    rows = []
    sources = []
    days = []
    for row in signals.to_dict("records"):
        market, code = row["exchange"], row["code"]
        group = items[(items.exchange == market) & (items.code == code)]
        row.update(summarize_text(group, market))
        row["window_end_utc"] = as_of.isoformat()
        row["window_start_utc"] = (as_of - pd.Timedelta(days=WINDOW_DAYS)).isoformat()
        row["source_names"] = ", ".join(
            NAMES[s] for s in SOURCES[market] if s in set(group.source)
        )
        for src in (*SOURCES[market], "exa"):
            part = group[group.source == src]
            status = (
                coverage.loc[(market, code, src), "status"]
                if src != "exa"
                else "sample"
            )
            if src == "telegram" and not len(part) and status == "not_run":
                continue
            sources.append(
                {
                    "exchange": market,
                    "code": code,
                    "source": NAMES[src],
                    "status": status if len(part) else "no eligible sample",
                    "items": len(part),
                    "days": (
                        (as_of - part.published_utc).dt.total_seconds() // 86400
                    ).nunique(),
                    "tone": part.score.mean(),
                    "channel_counts": int(part.channel_subscribers.notna().sum())
                    if src == "telegram" and "channel_subscribers" in part
                    else None,
                    "known_forwards": int(part.forwarded.eq(True).sum())
                    if src == "telegram" and "forwarded" in part
                    else None,
                    **{k: part[k].count() if src != "exa" else None for k in METRICS},
                }
            )
        for i in range(WINDOW_DAYS - 1, -1, -1):
            end = as_of - pd.Timedelta(days=i)
            chunk = group[
                (group.published_utc > end - pd.Timedelta(days=1))
                & (group.published_utc <= end)
            ]
            days.append(
                {
                    "exchange": market,
                    "code": code,
                    "end": end.isoformat(),
                    **summarize_text(chunk, market),
                }
            )
        f = lookup.get((market, code, row["target_session"]))
        row["research_close"] = f["research_close"] if f else None
        row["research_issued"] = f["issued_utc"] if f else None
        row["research_tone"] = f["tone"] if f else None
        row["research_sources"] = f["sources"] if f else None
        row["research_cutoff"] = f["as_of_utc"] if f else None
        row["corrected_ridge_close"] = f["ridge_close"] if f else None
        row["model"] = "Research" if f else "Price only"
        row["forecast_close"] = f["research_close"] if f else row["price_close"]
        row["forecast_return"] = f["research_return"] if f else row["price_return"]
        value = row["forecast_return"]
        row["direction"] = (
            None
            if pd.isna(value)
            else "Up"
            if value > 0
            else "Down"
            if value < 0
            else "Flat"
        )
        rows.append(row)
    table = pd.concat(
        [rank(g) for _, g in pd.DataFrame(rows).groupby("exchange")], ignore_index=True
    )
    return table, pd.DataFrame(sources), pd.DataFrame(days), test


def attach_preopen(table, test, reports, issued):
    """Prefer the separately frozen pre-open estimate when it exists for this target."""
    if not (reports / "preopen_metrics.csv").exists():
        return table, test
    summary = pd.read_csv(reports / "preopen_metrics.csv", dtype={"code": str})
    cols = [*KEY, "end", "preopen_mae", "preopen_direction", "active"]
    checks = summary.loc[summary.period == "test", cols].rename(
        columns={"end": "session"}
    )
    table = table.merge(checks, on=[*KEY, "session"], how="left", validate="one_to_one")
    compare = pd.read_csv(reports / "preopen_predictions.csv", dtype={"code": str})
    on = [*KEY, "target_session"]
    test = test.merge(
        compare.loc[compare.period == "test", [*on, "preopen_close"]],
        on=on,
        how="left",
        validate="one_to_one",
    )
    if issued:
        cols = [
            "preopen_close",
            "adjusted_close",
            "adjusted_return",
            "issued_utc",
            "sources",
            "tone",
            "preopen_return",
        ]
        by_date = pd.DataFrame(issued)[on + cols].rename(
            columns={c: "new_" + c for c in cols}
        )
        table = table.merge(by_date, on=on, how="left", validate="one_to_one")
        for prefix, label in [("preopen", "Pre-open"), ("adjusted", "Pre-open + tone")]:
            ok = table["new_" + prefix + "_close"].notna()
            table.loc[ok, "model"] = label
            for key in ["close", "return"]:
                table.loc[ok, "forecast_" + key] = table.loc[
                    ok, "new_" + prefix + "_" + key
                ]
            table.loc[ok, "direction"] = table.loc[ok, "forecast_return"].map(
                lambda v: "Up" if v > 0 else "Down" if v < 0 else "Flat"
            )
    return table, test


def attach_extras(table, test, reports, peers):
    from .models.automakers import SELECTED

    def read(name):
        return pd.read_csv(reports / f"{name}.csv", dtype={"code": str})

    if (reports / "krx_confirmation.csv").is_file():
        proof = read("krx_confirmation").rename(
            columns={"reference_close": "alternate_close", "close": "reference_close"}
        )
        keys = [*KEY, "session", "reference_close", "alternate_close"]
        proof = proof.reindex(
            columns=keys
            + [
                "resolution",
                "regular_confirmed",
                "after_confirmed",
                "after_price",
                "after_utc",
            ]
        )
        table = table.merge(proof, on=keys, how="left", validate="one_to_one")
    if (reports / "public_supplement.csv").is_file():
        counts = read("public_supplement")
        table = table.merge(
            counts[[*KEY, "both_counts", "with_reposts", "automated"]],
            on=KEY,
            how="left",
            validate="one_to_one",
        )
    on = [*KEY, "target_session"]
    if peers is not None and (reports / "automaker_metrics.csv").is_file():
        stats = (
            read("automaker_metrics")
            .query("period=='test'")
            .rename(columns={"end": "session"})
        )
        table = table.merge(
            stats[[*KEY, "session", "auto_direction_pct", "auto_mae_krw"]],
            on=[*KEY, "session"],
            how="left",
            validate="one_to_one",
        )
        past = read("automaker_predictions").query("period=='test'")
        test = test.merge(
            past[[*on, "auto_close"]], on=on, how="left", validate="one_to_one"
        )
        use = table.code.eq(SELECTED) & table.auto_direction_pct.notna()
        table["prior_preopen_direction"] = table.preopen_direction
        table["prior_preopen_mae"] = table.preopen_mae
        table.loc[use, "preopen_direction"] = table.loc[use, "auto_direction_pct"]
        table.loc[use, "preopen_mae"] = table.loc[use, "auto_mae_krw"]
        test.loc[test.code.eq(SELECTED) & test.auto_close.notna(), "preopen_close"] = (
            test.auto_close
        )
    if peers:
        cols = [
            "preopen_close",
            "adjusted_close",
            "preopen_return",
            "adjusted_return",
            "issued_utc",
            "sources",
            "tone",
        ]
        record = pd.DataFrame(peers)[on + cols].rename(
            columns={k: "peer_" + k for k in cols}
        )
        table = table.merge(record, on=on, how="left", validate="one_to_one")
        for variant, label in [
            ("preopen", "Auto peers"),
            ("adjusted", "Auto peers + tone"),
        ]:
            use = table.code.eq(SELECTED) & table["peer_" + variant + "_close"].notna()
            table.loc[use, "model"] = label
            for k in ["return", "close"]:
                table.loc[use, "forecast_" + k] = table.loc[
                    use, "peer_" + variant + "_" + k
                ]
            table.loc[use, "direction"] = table.loc[use, "forecast_return"].map(
                lambda value: "Up" if value > 0 else "Down" if value < 0 else "Flat"
            )
    return table, test


def run(as_of, forecasts, root=ROOT, issued=None, peers=None):
    table, sources, days, test = collect(root, as_of, forecasts)
    reports = root / "reports"
    table = current_positions(table, datetime.now(UTC))
    table, test = attach_preopen(table, test, reports, issued)
    table, test = attach_extras(table, test, reports, peers)
    # Only derived fields and public article references are needed for display.
    data = root / "data/processed"
    prices = pd.read_parquet(
        data / "features/sessions.parquet",
        columns=[*KEY, "session", "close", "support_20", "resistance_20"],
    )
    prices.sort_values("session").groupby(KEY).tail(60).to_csv(
        reports / "price_chart.csv", index=False
    )
    items = sample(pd.read_parquet(data / "sentiment/items.parquet"), as_of)
    public = items.loc[
        items.kind == "news",
        [*KEY, "published_utc", "title", "publisher", "score", "url"],
    ]
    public.to_json(
        reports / "news_links.json",
        orient="records",
        date_format="iso",
        force_ascii=False,
    )
    for name, frame in [
        ("market_overview", table),
        ("source_coverage", sources),
        ("daily_tone", days),
    ]:
        frame.to_csv(reports / f"{name}.csv", index=False, encoding="utf-8-sig")
    for exchange, g in table.groupby("exchange"):
        rank(g)[
            [
                "exchange",
                "code",
                "name",
                "currency",
                "session",
                "close_utc",
                "reference_close",
                "mentions",
                "source_names",
                "articles",
                "tone",
                "direction",
                "forecast_return",
                "forecast_close",
                "model",
                "target_session",
                "position",
                "reason",
                "support_20",
                "resistance_20",
                "close_disagreement",
            ]
        ].to_csv(reports / f"{exchange}_ranking.csv", index=False, encoding="utf-8-sig")
    template = Path(__file__).with_name("report.html")

    def records(frame):
        return json.loads(frame.to_json(orient="records", date_format="iso"))

    fields = ["exchange", "code", "target_session", "actual_close", "price_close"]
    if "preopen_close" in test:
        fields.append("preopen_close")
    payload = {
        "stocks": records(table),
        "coverage": records(sources),
        "daily": records(days),
        "test": records(test.loc[test.fold == "test", fields]),
    }
    for key, filename in {
        "comparisons": "sentiment_comparison",
        "perStock": "sentiment_by_stock",
        "trials": "prospective_trials",
        "observed": "prospective_metrics",
        "models": "common_dates",
    }.items():
        artifact = reports / f"{filename}.csv"
        payload[key] = (
            records(pd.read_csv(artifact, dtype={"code": str}))
            if artifact.exists()
            else []
        )
    summary_file = reports / (
        "selected_summary.csv"
        if peers is not None and (reports / "selected_summary.csv").exists()
        else "preopen_summary.csv"
    )
    payload["summary"] = (
        records(pd.read_csv(summary_file)) if summary_file.exists() else []
    )
    html = template.read_text(encoding="utf-8").replace(
        "__DATA__",
        json.dumps(payload, ensure_ascii=True, allow_nan=False).replace("<", "\\u003c"),
    )
    path = reports / "market_report.html"
    temp = path.with_suffix(".tmp")
    temp.write_text(html, encoding="utf-8")
    temp.replace(path)
    print("Saved", len(table), "stock profiles and", len(sources), "source checks")
    return table
