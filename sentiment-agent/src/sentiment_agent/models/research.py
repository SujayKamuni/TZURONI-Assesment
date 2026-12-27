"""Separate forward-only forecasts at a real information cutoff before the next open."""

import json
from datetime import UTC, datetime
from math import isfinite

import exchange_calendars as xc
import pandas as pd

from ..config import CALENDARS, ROOT, WINDOW_DAYS
from ..features.engineering import INDEX
from ..ingest.social import SOURCES
from ..prepare.dataset import KEY
from .forecast import archive, forecast_stock, next_target

# Explicit research hypothesis. This is never a fitted or validated sentiment weight.
SENSITIVITY = 0.25


def sample(items, as_of):
    """No post, article or engagement snapshot from after the information cutoff."""
    return items.loc[
        (items.published_utc > as_of - pd.Timedelta(days=WINDOW_DAYS))
        & (items.published_utc <= items.observed_utc)
        & (items.observed_utc <= as_of)
        & items.eligible
        & items.score.between(-1, 1)
    ].copy()


def summarize_text(group, exchange):
    social = group.loc[(group.kind == "social") & group.source.isin(SOURCES[exchange])]
    news = group.loc[(group.kind == "news") & (group.source == "exa")]
    means = social.groupby("source").score.mean()
    score = (means.mean() + news.score.mean()) / 2 if len(means) and len(news) else None
    return {
        "mentions": len(social),
        "sources": len(means),
        "articles": len(news),
        "social_tone": float(means.mean()) if len(means) else None,
        "news_tone": float(news.score.mean()) if len(news) else None,
        "tone": float(score) if score is not None else None,
        "latest_observation": group.observed_utc.max().isoformat()
        if len(group)
        else None,
    }


def estimate(base, volatility, tone):
    if any(pd.isna(v) or not isfinite(v) for v in (base, volatility, tone)):
        return None
    if not (-1 <= tone <= 1 and volatility > 0 and abs(base) < 0.5):
        return None
    adjusted = base + SENSITIVITY * volatility * tone
    return adjusted if abs(adjusted) < 0.5 else None


def issue(panel, items, as_of, folder):
    window = sample(items, as_of)
    records = []
    for exchange, market in panel.groupby("exchange"):
        ref = market.available_utc.max()
        session, target, deadline = next_target(exchange, ref, ref)
        opening = xc.get_calendar(CALENDARS[exchange]).session_open(target)
        path = folder / f"{exchange}_{target.date()}.json"
        if path.exists():
            records.extend(json.loads(path.read_text(encoding="utf-8")))
            continue
        if not ref <= as_of < opening:
            continue
        batch = []
        for (_, code), stock in market.groupby(KEY):
            r = stock.loc[stock.session == session].iloc[0]
            price, models = forecast_stock(stock, session)
            text = summarize_text(
                window.loc[(window.exchange == exchange) & (window.code == code)],
                exchange,
            )
            base = price["price_return"]
            adjusted = estimate(base, r.volatility_20, text["tone"])
            if adjusted is None:
                continue
            batch.append(
                {
                    "exchange": exchange,
                    "code": code,
                    "session": str(session.date()),
                    "target_session": str(target.date()),
                    "as_of_utc": as_of.isoformat(),
                    "target_open_utc": opening.isoformat(),
                    "target_close_utc": deadline.isoformat(),
                    "reference_close": float(r.close),
                    "currency": r.currency,
                    **text,
                    "volatility_20": float(r.volatility_20),
                    "sensitivity": SENSITIVITY,
                    "ridge_return": base,
                    "ridge_close": price["price_close"],
                    "research_return": adjusted,
                    "research_close": float(r.close) * (1 + adjusted),
                    "price_model": models["price"],
                }
            )
        issued = datetime.now(UTC)
        if batch and as_of <= issued < opening:
            for row in batch:
                row["issued_utc"] = issued.isoformat()
            records.extend(archive(path, batch))
    return records


def track(panel, folder):
    prices = panel.set_index(INDEX)
    rows = []
    for path in sorted(folder.glob("*.json")):
        for row in json.loads(path.read_text(encoding="utf-8")):
            row.pop("price_model")
            if not (
                pd.Timestamp(row["latest_observation"])
                <= pd.Timestamp(row["as_of_utc"])
                <= pd.Timestamp(row["issued_utc"])
                < pd.Timestamp(row["target_open_utc"])
            ):
                raise ValueError("Research forecast time mismatch")
            key = (row["exchange"], row["code"], pd.Timestamp(row["target_session"]))
            row["status"] = "pending"
            if key in prices.index:
                actual = prices.loc[key]
                row.update(
                    actual_close=actual.close,
                    target_action=bool(actual.action_flag),
                    status="split excluded" if actual.stock_splits else "observed",
                )
                if not actual.stock_splits:
                    for col in ["reference", "ridge", "research"]:
                        row[col + "_abs_error"] = abs(
                            row[col + "_close"] - actual.close
                        )
                    row["direction_hit"] = (row["research_return"] > 0) - (
                        row["research_return"] < 0
                    ) == int(actual.close > row["reference_close"]) - int(
                        actual.close < row["reference_close"]
                    )
            rows.append(row)
    return pd.DataFrame(rows)


def run(as_of, root=ROOT):
    data = root / "data/processed"
    folder = root / "reports/research"
    folder.mkdir(parents=True, exist_ok=True)
    x = pd.read_parquet(data / "features/sessions.parquet")
    panel = x.merge(
        pd.read_parquet(data / "features/targets.parquet"),
        on=INDEX,
        validate="one_to_one",
    )
    items = pd.read_parquet(data / "sentiment/items.parquet")
    latest = issue(panel, items, as_of, folder)
    tracking = track(panel, folder)
    tracking.to_csv(
        root / "reports/research_tracking.csv", index=False, encoding="utf-8-sig"
    )
    print(len(latest), "archived pre-open research forecasts")
    return latest
