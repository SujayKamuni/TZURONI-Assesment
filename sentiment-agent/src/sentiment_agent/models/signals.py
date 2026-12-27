"""Offline indicative positions for the latest forecast. No order execution."""

from datetime import UTC, datetime
from math import isclose, isfinite

import pandas as pd

from ..config import ROOT, load_assets
from ..prepare.dataset import KEY
from .evaluate import BLOCK
from .forecast import MIN_ROWS, next_target

FEATURES = [
    "available_utc",
    "close",
    "support_20",
    "resistance_20",
    "action_flag",
    "close_disagreement",
    "enhanced_ready",
    "social_count",
    "social_sources",
    "news_count",
    "social_score",
    "news_score",
    "combined_score",
]
METRICS = [
    "start",
    "end",
    "n",
    "scheduled",
    "status",
    "price_mae",
    "baseline_price_mae",
    "direction_pct",
    "extreme_returns",
    "baseline",
]


def finite(*values):
    return all(pd.notna(v) and isfinite(v) for v in values)


def validation_issue(r):
    for prefix, baseline in [
        ("enhanced", "matched_price"),
        ("matched_price", "no_change"),
    ]:
        test = {k: r[f"{prefix}_test_{k}"] for k in METRICS}
        if (
            test["status"] != "scored"
            or test["baseline"] != baseline
            or test["n"] != BLOCK
            or test["scheduled"] != BLOCK
            or test["end"] != r["session"]
            or test["start"] != r["enhanced_test_start"]
            or not finite(
                test["price_mae"], test["baseline_price_mae"], test["direction_pct"]
            )
        ):
            return "Matched validation is incomplete or outdated"
        if test["extreme_returns"] != 0:
            return "extreme test predictions"
    error = r["enhanced_test_price_mae"]
    if not (
        0
        <= error
        < min(
            r["enhanced_test_baseline_price_mae"],
            r["matched_price_test_baseline_price_mae"],
        )
    ):
        return "enhanced error did not beat both benchmarks"
    if not 50 < r["enhanced_test_direction_pct"] <= 100:
        return "insufficient directional accuracy"
    return None


def decide(r, now):
    reasons = []
    cutoff = pd.Timestamp(r["cutoff_utc"])
    issued = pd.Timestamp(r["issued_utc"])
    deadline = pd.Timestamp(r["target_close_utc"])
    if not cutoff <= issued <= now < deadline:
        reasons.append("forecast outside validity window")
    else:
        session, target, close = next_target(r["exchange"], cutoff, cutoff)
        if (
            session != pd.Timestamp(r["session"])
            or target != pd.Timestamp(r["target_session"])
            or close != deadline
        ):
            reasons.append("incorrect forecast session")
    price = r["reference_close"]
    low, high = r["support_20"], r["resistance_20"]
    if (
        not finite(price, r["close"], low, high)
        or not 0 < low <= price <= high
        or not isclose(price, r["close"])
        or cutoff != r["available_utc"]
    ):
        reasons.append("inconsistent price snapshot")
    if r["reference_action"] or r["action_flag"]:
        reasons.append("Corporate action on reference date")
    if r["close_disagreement"]:
        reasons.append("Closing prices disagree")
    score = r["combined_score"]
    if (
        not r["enhanced_ready"]
        or not finite(
            r["social_sources"],
            r["social_count"],
            r["news_count"],
            r["social_score"],
            r["news_score"],
            score,
        )
        or r["social_sources"] < 2
        or r["social_count"] < r["social_sources"]
        or r["news_count"] < 1
        or max(abs(r["social_score"]), abs(r["news_score"])) > 1
        or not isclose(score, (r["social_score"] + r["news_score"]) / 2, abs_tol=1e-10)
    ):
        reasons.append("Too little text observed by the reference close")
    move = r["enhanced_return"]
    predicted = r["enhanced_close"]
    if (
        not finite(move, predicted, r["paired_rows"], price)
        or r["paired_rows"] < MIN_ROWS
        or abs(move) >= 0.5
        or not isclose(predicted, price * (1 + move))
    ):
        reasons.append("No usable trained sentiment forecast")
    issue = validation_issue(r)
    if issue:
        reasons.append(issue)
    if reasons:
        return "Withheld", " | ".join(reasons)
    if abs(predicted - price) <= r["enhanced_test_price_mae"]:
        return "Flat", "expected move within test mean absolute error"
    if move * score <= 0:
        return "Flat", "sentiment does not confirm forecast direction"
    if not low < predicted < high:
        return "Flat", "forecast reaches or crosses support or resistance"
    return (
        "Long" if move > 0 else "Short"
    ), "sentiment confirms move beyond test error within price range"


def run(root=ROOT):
    reports = root / "reports"

    def read(name):
        return pd.read_csv(reports / name, dtype={"code": str})

    forecasts = read("forecasts_latest.csv")
    tests = read("validation_metrics.csv")
    assets = load_assets(root / "config/assets.csv")
    features = pd.read_parquet(root / "data/processed/features/sessions.parquet")
    latest = features.sort_values("session").groupby(KEY).tail(1).copy()
    latest["session"] = latest.session.dt.strftime("%Y-%m-%d")
    keys = [*KEY, "session", "currency"]
    table = forecasts.merge(latest[keys + FEATURES], on=keys, validate="one_to_one")
    if len(table) != len(forecasts) or set(table.set_index(KEY).index) != set(
        assets.set_index(KEY).index
    ):
        raise ValueError("Refresh features and forecasts for all configured stocks")
    for model in ("price", "matched_price", "enhanced"):
        test = tests.loc[
            (tests.fold == "test") & (tests.model == model),
            [*KEY, "currency", *METRICS],
        ]
        table = table.merge(
            test.rename(columns={k: f"{model}_test_{k}" for k in METRICS}),
            how="left",
            on=[*KEY, "currency"],
            validate="one_to_one",
        )
    now = datetime.now(UTC)
    decisions = [decide(row, now) for row in table.to_dict("records")]
    table["position"], table["reason"] = zip(*decisions, strict=True)
    table["evaluated_utc"] = now.isoformat()
    first = [
        *KEY,
        "name",
        "position",
        "reason",
        "session",
        "target_session",
        "currency",
        "reference_close",
        "support_20",
        "resistance_20",
        "price_direction",
        "price_close",
        "combined_score",
        "enhanced_close",
    ]
    table = table[first + [c for c in table if c not in first]]
    table.to_csv(reports / "signals_latest.csv", index=False, encoding="utf-8-sig")
    print(
        table[["exchange", "code", "price_direction", "position"]].to_string(
            index=False
        )
    )
    return table


if __name__ == "__main__":
    run()
