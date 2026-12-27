import json
from datetime import UTC, datetime

import pandas as pd
import pytest

from sentiment_agent.config import load_assets
from sentiment_agent.ingest.export import convert, match
from sentiment_agent.ingest.prices import reconcile, schedule
from sentiment_agent.models.research import estimate, sample, summarize_text, track
from sentiment_agent.prepare.dataset import rolling_inputs
from sentiment_agent.report import current_positions, rank

NOW = pd.Timestamp("2026-12-26T12:00Z")
ASSETS = list(load_assets().itertuples())


def test_price_correction_requires_independent_price_agreement():
    a = next(r for r in ASSETS if r.code == "005930")
    days = schedule("KRX", datetime(2026, 12, 26, tzinfo=UTC))[0].tail(2)
    source = pd.DataFrame(
        {
            "Open": 200,
            "Close": 201,
            "Low": 199,
            "High": 203,
            "Adj Close": 200,
            "Volume": 21,
            "Stock Splits": 0,
            "Dividends": 0,
        },
        index=days.index.tz_localize("Asia/Seoul"),
    )
    ref = pd.DataFrame(
        {"open": 200, "close": [201, 202], "low": 199, "high": 203, "volume": 7000000},
        index=days.index,
    )
    info = {
        "symbol": a.price_symbol,
        "exchangeName": "KSC",
        "currency": "KRW",
        "exchangeTimezoneName": "Asia/Seoul",
    }
    prices = reconcile(a, days, source, ref, info, {})
    assert prices.volume.tolist() == [7000000, 21]
    assert prices.close_disagreement.tolist() == [False, True]
    assert prices.volume_conflict.tolist() == [True, False]
    assert prices.yahoo_volume.tolist() == [21, 21]


def test_tickers_and_links():
    naver = next(a for a in ASSETS if a.code == "035420")
    assert not match(naver, "https:& #x2F;& #x2F;blog.naver.com& #x2F;123")
    assert match(naver, "035420 주식") == "035420"
    assert match(naver, "$035420") == "$035420"
    post = {
        "writtenAt": NOW.isoformat(),
        "stockCode": "005930",
        "postId": "11",
        "text": "삼성전자 vs 네이버",
    }
    assert {r["code"] for r in convert(post, "naver", ASSETS, NOW, NOW, "sample")} == {
        "005930",
        "035420",
    }
    assert not list(
        convert(post, "naver", ASSETS, NOW + pd.Timedelta(minutes=1), NOW, "sample")
    )


def test_first_observation_survives_window_change(tmp_path):
    old = pd.DataFrame(
        [
            {
                "exchange": "HKEX",
                "code": "00700",
                "source": "moomoo",
                "post_id": "40",
                "likes": 2,
                "published_utc": NOW - pd.Timedelta(days=1),
                "collected_utc": NOW,
            }
        ]
    )
    prices = pd.DataFrame(
        [{"exchange": "HKEX", "open_utc": NOW - pd.Timedelta(days=100)}]
    )
    rolling_inputs(old, "social", prices, tmp_path)
    updated = old.assign(likes=200, collected_utc=NOW + pd.Timedelta(days=1))
    saved = rolling_inputs(updated, "social", prices, tmp_path)
    assert len(saved) == 1 and saved.iloc[0].likes == 2
    assert saved.iloc[0].collected_utc == NOW


def test_no_future_sentiment_or_old_posts():
    frame = pd.DataFrame(
        {
            "kind": ["social"] * 5 + ["news"],
            "source": ["lihkg", "moomoo", "moomoo", "lihkg", "lihkg", "exa"],
            "score": [-1.0, 1.0, 1.0, -1.0, -1.0, 0.6],
            "eligible": True,
            "published_utc": [NOW - pd.Timedelta(days=d) for d in (1, 1, 1, 10, 1, 1)],
            "observed_utc": [NOW] * 4 + [NOW + pd.Timedelta(hours=1), NOW],
        }
    )
    eligible = sample(frame, NOW)
    result = summarize_text(eligible, "HKEX")
    assert (
        result["sources"] == 2
        and result["mentions"] == 3
        and result["tone"] == pytest.approx(0.3)
    )
    assert summarize_text(eligible.iloc[:-1], "HKEX")["tone"] is None
    assert estimate(0.01, 0.02, result["tone"]) == pytest.approx(0.0115)
    assert estimate(0.01, 0.02, None) is None
    assert estimate(0.01, 0.02, -0.5) < 0.01


def test_forward_comparison_and_leakage(tmp_path):
    panel = pd.DataFrame(
        [
            {
                "exchange": "HKEX",
                "code": "00700",
                "session": pd.Timestamp("2026-12-28"),
                "close": 100,
                "action_flag": False,
                "stock_splits": 0,
            }
        ]
    )
    row = {
        "exchange": "HKEX",
        "code": "00700",
        "target_session": "2026-12-28",
        "reference_close": 99.5,
        "research_close": 101,
        "ridge_close": 102,
        "research_return": 0.015,
        "price_model": {},
        "issued_utc": NOW.isoformat(),
        "latest_observation": NOW.isoformat(),
        "as_of_utc": NOW.isoformat(),
        "target_open_utc": "2026-12-28T01:30:00+00:00",
    }
    path = tmp_path / "first.json"
    path.write_text(json.dumps([row]))
    assert track(panel.iloc[:0], tmp_path).iloc[0].status == "pending"
    scored = track(panel, tmp_path).iloc[0]
    assert (
        scored.direction_hit
        and scored.research_abs_error == 1
        and scored.ridge_abs_error == 2
    )
    row["issued_utc"] = row["target_open_utc"]
    path.write_text(json.dumps([row]))
    with pytest.raises(ValueError, match="time mismatch"):
        track(panel, tmp_path)


def test_ranking_direction_nulls_expiry():
    frame = pd.DataFrame(
        {
            "code": ["02", "01", "03"],
            "mentions": [9, 9, 1],
            "tone": [0.5, None, -0.1],
            "forecast_return": [0.1, -0.1, 0.2],
            "target_close_utc": [NOW.isoformat()] * 3,
            "position": "Long",
            "reason": "test",
        }
    )
    assert rank(frame).code.tolist() == ["01", "02", "03"]
    assert rank(frame, "Sentiment", True).code.tolist() == ["03", "02", "01"]
    assert rank(frame, "Direction").code.tolist() == ["03", "02", "01"]
    assert current_positions(frame, NOW).position.eq("Withheld").all()
