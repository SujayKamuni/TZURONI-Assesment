import pandas as pd
import pytest

from sentiment_agent.features.engineering import (
    INDEX,
    add_text,
    check_observations,
    outcomes,
    price_features,
)
from sentiment_agent.features.sentiment import aggregate


def bars(code="01"):
    d = pd.date_range("2026-01-01", periods=24, freq="B")
    return pd.DataFrame(
        {
            "exchange": "HKEX",
            "code": code,
            "session": d,
            "close": range(100, 124),
            "low": range(99, 123),
            "high": range(101, 125),
            "volume": range(10, 34),
            "stock_splits": 0.0,
            "action_flag": False,
            "available_utc": d.tz_localize("UTC") + pd.Timedelta(hours=9),
            "close_utc": d.tz_localize("UTC") + pd.Timedelta(hours=8),
        }
    )


def test_windows_and_ticker_boundaries():
    x = price_features(pd.concat([bars("02"), bars()]).iloc[::-1])
    assert x.index[x.price_ready].tolist() == [20, 21, 22, 23, 44, 45, 46, 47]
    row = x.iloc[20]
    assert (row.support_20, row.resistance_20) == (100, 121)
    assert row.return_20 == pytest.approx(0.2)
    assert row.return_1_lag == pytest.approx(119 / 118 - 1)
    assert row.volatility_5 == pytest.approx(x.return_1.iloc[16:21].std())
    assert row.volume_vs_prior_20 == pytest.approx(30 / 19.5 - 1)
    assert pd.isna(x.return_1.iloc[24])
    y = outcomes(x)
    assert y.target_return.isna().sum() == 2
    assert pd.isna(y.target_session.iloc[23])
    assert y.target_available_utc.iloc[20] == x.available_utc.iloc[21]


def test_future_only_affects_target():
    b = bars()
    before = price_features(b)
    b.loc[21:, ["low", "high", "close", "volume"]] *= 2
    after = price_features(b)
    pd.testing.assert_frame_equal(before.iloc[:21], after.iloc[:21])
    assert outcomes(before).target_return[20] != outcomes(after).target_return[20]


def test_split_and_zero_volume():
    b = bars()
    b.loc[19, "volume"] = 0
    b.loc[22, "stock_splits"] = 2
    x = price_features(b)
    assert pd.isna(x.volume_change[20])
    assert pd.isna(x.return_1[22])
    assert pd.isna(x.support_20[23])
    assert pd.isna(outcomes(x).target_return[21])


def test_neutral_and_missing_sessions():
    b = price_features(bars())
    daily = b.loc[[19, 20, 22, 23], INDEX].assign(
        social_score=[0.0, 0.2, 0.6, 0.6],
        news_score=0.0,
        social_count=[2, 1, 3, 4],
        news_count=1,
        combined_score=[0.0, 0.1, 0.3, 0.3],
    )
    x = add_text(b, daily)
    assert x.enhanced_ready[20] and x.social_score_change[20] == 0.2
    assert x.social_count_change[20] == -1
    assert pd.isna(x.social_score[21]) and pd.isna(x.social_score_change[22])
    assert not x.enhanced_ready[22]
    assert x.social_score_change[23] == 0


def test_after_close_and_pending_items():
    b = bars()
    events = b.loc[[0], INDEX].assign(
        published_utc=b.close_utc[0],
        observed_utc=b.close_utc[0],
        kind="news",
        source="exa",
        score=0.0,
        weight=1.0,
    )
    daily = aggregate(events, "session", True)
    items = events.rename(columns={"session": "observed_session"})
    pending = items.assign(observed_session=b.session.max() + pd.Timedelta(days=1))
    check_observations(b, pd.concat([items, pending]), daily)
    with pytest.raises(ValueError, match="unavailable"):
        check_observations(b, items.assign(observed_utc=b.available_utc[0]), daily)
    with pytest.raises(AssertionError):
        check_observations(b, pending, daily)
