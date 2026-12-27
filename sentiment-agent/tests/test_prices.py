from datetime import UTC, datetime

import pandas as pd
import pytest

from sentiment_agent.config import load_assets
from sentiment_agent.ingest.prices import FIELDS, reconcile, schedule


def test_half_day_cutoff():
    before, following = schedule("HKEX", datetime(2026, 12, 24, 4, 10, tzinfo=UTC))
    assert before.index[-1] == pd.Timestamp("2026-12-23")
    assert following == pd.Timestamp("2026-12-24")
    after, following = schedule("HKEX", datetime(2026, 12, 24, 4, 15, tzinfo=UTC))
    assert after.close.iloc[-1] == pd.Timestamp("2026-12-24T04:00Z")
    assert following == pd.Timestamp("2026-12-28")


def test_korean_exceptions():
    days, _ = schedule("KRX", datetime(2026, 12, 26, tzinfo=UTC))
    assert "2026-07-17" not in days.index
    assert "2026-06-03" not in days.index
    assert days.loc["2026-11-19", "close"] == pd.Timestamp("2026-11-19T07:30Z")


@pytest.fixture
def sample():
    a = next(load_assets().itertuples())
    days = schedule("HKEX", datetime(2026, 12, 26, tzinfo=UTC))[0].tail(2)
    ref = pd.DataFrame(
        [[10, 11, 9, 10, 500], [12, 14, 11, 13, 400]], index=days.index, columns=FIELDS
    )
    source = pd.DataFrame(
        {
            "Open": [10, 11],
            "High": [12, 11],
            "Low": [9, 11],
            "Close": [11, 11],
            "Volume": [500, 0],
            "Dividends": [1, 0],
            "Stock Splits": [0, 0],
            "Adj Close": [10, 11],
        },
        index=days.index.tz_localize("Asia/Hong_Kong"),
    )
    meta = {
        "symbol": a.price_symbol,
        "exchangeName": "HKG",
        "currency": "HKD",
        "exchangeTimezoneName": "Asia/Hong_Kong",
    }
    return a, days, source, ref, meta, {}


def test_replacement_and_disagreement(sample):
    frame = reconcile(*sample)
    assert frame.source.tolist() == ["yahoo", "tencent"]
    assert frame.close.tolist() == [11, 13]
    assert frame.close_disagreement.tolist() == [True, False]
    assert frame.action_flag.tolist() == [True, False]
    assert pd.isna(frame.adj_close.iloc[-1])
    assert frame.session.iloc[-1] == pd.Timestamp("2026-12-24")
    assert frame.code.tolist() == ["00700", "00700"]


def test_no_synthetic_price(sample):
    sample[3].iloc[-1, 1] = 1
    with pytest.raises(ValueError, match="no valid bar"):
        reconcile(*sample)


def test_currency_guard(sample):
    sample[4]["currency"] = "USD"
    with pytest.raises(ValueError, match="metadata"):
        reconcile(*sample)


def test_hkex_mismatch(sample):
    sample[-1][sample[1].index[-1]] = {"00700": {"close": 14}}
    with pytest.raises(ValueError, match="HKEX mismatch"):
        reconcile(*sample)
