"""Offline session features. Future outcomes live in a separate table."""

import pandas as pd

from ..config import ROOT, load_assets
from ..prepare.dataset import KEY, prepare_prices
from .sentiment import aggregate

INDEX = [*KEY, "session"]
PRICE_INPUTS = [
    "return_1",
    "return_5",
    "return_20",
    "return_1_lag",
    "volatility_5",
    "volatility_20",
    "volume_change",
    "volume_vs_prior_20",
    "above_support",
    "below_resistance",
]
TEXT_INPUTS = [
    "social_count",
    "news_count",
    "social_score",
    "news_score",
    "social_score_change",
    "news_score_change",
    "social_count_change",
    "news_count_change",
]


def price_features(prices):
    x = prices.sort_values(INDEX).reset_index(drop=True).copy()
    # Do not mix different share units in any trailing window.
    segment = x.stock_splits.ne(0).groupby([x[k] for k in KEY]).cumsum()
    for _, g in x.groupby([*KEY, segment]):
        close, volume = g.close, g.volume
        daily = close.pct_change(fill_method=None)
        for n in (1, 5, 20):
            x.loc[g.index, f"return_{n}"] = close.pct_change(n, fill_method=None)
        x.loc[g.index, "return_1_lag"] = daily.shift()
        for n in (5, 20):
            x.loc[g.index, f"volatility_{n}"] = daily.rolling(n).std()
        for col, base in [
            ("volume_change", volume.shift()),
            ("volume_vs_prior_20", volume.shift().rolling(20).mean()),
        ]:
            x.loc[g.index, col] = volume / base.where(base.gt(0)) - 1
        x.loc[g.index, "support_20"] = g.low.rolling(20).min()
        x.loc[g.index, "resistance_20"] = g.high.rolling(20).max()
    x["above_support"] = 1 - x.support_20 / x.close
    x["below_resistance"] = x.resistance_20 / x.close - 1
    x["price_ready"] = x[PRICE_INPUTS].notna().all(axis=1)
    return x


def outcomes(x):
    following = x.groupby(KEY)[
        ["session", "available_utc", "close", "stock_splits", "action_flag"]
    ].shift(-1)
    y = x[INDEX].copy()
    y["target_session"] = following.session
    y["target_available_utc"] = following.available_utc
    y["target_action"] = following.action_flag.astype("boolean")
    y["target_return"] = (following.close / x.close - 1).where(
        following.stock_splits.eq(0)
    )
    return y


def daily_dates(frame, date):
    out = frame.rename(columns={date: "session"}).copy()
    out["session"] = pd.to_datetime(out.session)
    return out.sort_values(INDEX).reset_index(drop=True)


def check_observations(prices, items, observed):
    events = daily_dates(items, "observed_session").merge(
        prices[INDEX + ["close_utc"]], on=INDEX, how="left", validate="many_to_one"
    )
    last = prices.groupby(KEY).session.max().rename("last_session")
    events = events.join(last, on=KEY)
    if (
        events[["session", "last_session", "observed_utc", "published_utc"]]
        .isna()
        .any()
        .any()
    ):
        raise ValueError("Missing event time or unknown stock")
    completed = events[events.session <= events.last_session]
    if not (
        (completed.published_utc <= completed.observed_utc)
        & (completed.observed_utc <= completed.close_utc)
    ).all():
        raise ValueError("Event unavailable at session close")
    expected = aggregate(completed, "session", True)
    expected["session"] = pd.to_datetime(expected.session)
    pd.testing.assert_frame_equal(
        observed, expected.reset_index(drop=True), check_dtype=False
    )


def add_text(panel, daily):
    # Join before differencing so a missing trading day breaks momentum.
    x = panel.sort_values(INDEX).merge(
        daily, on=INDEX, how="left", validate="one_to_one"
    )
    for col in [
        "social_score",
        "news_score",
        "combined_score",
        "social_count",
        "news_count",
    ]:
        x[col] = x[col].astype(float)
        x[col + "_change"] = x.groupby(KEY)[col].diff()
    for col in ["social_weighted", "combined_weighted", "social_sources"]:
        if col in x:
            x[col] = x[col].astype(float)
    x["both_present"] = x.social_score.notna() & x.news_score.notna()
    # A change in the set of channels is not a change in like-for-like tone.
    x["combined_score_change"] = x.combined_score_change.where(
        x.both_present & x.groupby(KEY).both_present.shift(fill_value=False)
    )
    if "price_ready" in x:
        x["enhanced_ready"] = x.price_ready & x[TEXT_INPUTS].notna().all(axis=1)
    return x


def build(root=ROOT):
    data = root / "data/processed"
    reports = root / "reports"
    dest = data / "features"
    assets = load_assets(root / "config/assets.csv")
    raw = pd.read_parquet(data / "prepared/sessions.parquet")
    prices = prepare_prices(raw.rename(columns={"price_source": "source"}), assets)
    scores = data / "sentiment"
    observed = daily_dates(
        pd.read_parquet(scores / "observed_daily.parquet"), "observed_session"
    )
    check_observations(prices, pd.read_parquet(scores / "items.parquet"), observed)
    x = add_text(price_features(prices), observed)
    y = outcomes(x)
    coverage = (
        x.assign(
            price_labeled=x.price_ready & y.target_return.notna(),
            enhanced_labeled=x.enhanced_ready & y.target_return.notna(),
        )
        .groupby(KEY)
        .agg(
            sessions=("session", "size"),
            latest=("session", "max"),
            price_ready=("price_ready", "sum"),
            price_labeled=("price_labeled", "sum"),
            both_present=("both_present", "sum"),
            enhanced_ready=("enhanced_ready", "sum"),
            enhanced_labeled=("enhanced_labeled", "sum"),
        )
        .reset_index()
    )
    latest = x.groupby(KEY).tail(1).merge(assets[KEY + ["name"]], on=KEY)
    publication = daily_dates(
        pd.read_parquet(scores / "publication_daily.parquet"), "publication_session"
    )
    # Only completed trading days are included in the exploratory report.
    retro = add_text(prices[INDEX], publication).dropna(subset=["combined_score"])
    dest.mkdir(parents=True, exist_ok=True)
    reports.mkdir(parents=True, exist_ok=True)
    x.to_parquet(dest / "sessions.parquet", index=False)
    y.to_parquet(dest / "targets.parquet", index=False)
    for name, table in [
        ("feature_coverage", coverage),
        ("features_latest", latest),
        (
            "retrospective_features",
            retro.rename(columns={"session": "publication_session"}),
        ),
    ]:
        table.to_csv(
            reports / f"{name}.csv",
            index=False,
            encoding="utf-8-sig",
            float_format="%.8g",
        )
    print(coverage.to_string(index=False))


if __name__ == "__main__":
    build()
