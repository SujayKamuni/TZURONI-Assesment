from datetime import UTC, datetime

import pandas as pd
import pytest

from sentiment_agent.config import load_assets
from sentiment_agent.ingest.prices import schedule
from sentiment_agent.prepare.dataset import (
    METRICS,
    align,
    assign,
    clean,
    prepare_text,
    utc,
)

ASSETS = load_assets()
DAYS = schedule("HKEX", datetime(2026, 12, 26, tzinfo=UTC))[0]


def sample():
    return {
        "exchange": "HKEX",
        "code": "00700",
        "source": "lihkg",
        "post_id": "A",
        "url": "https://example.org",
        "text": "騰訊 strong earnings and growth",
        "published_utc": pd.Timestamp("2026-12-23T05:00Z"),
        "collected_utc": pd.Timestamp("2026-12-25T12:00Z"),
        "matched_by": "騰訊",
        "likes": 0,
        "views": 1,
        "author_followers": None,
        "reposts": None,
    }


def test_cleaning_preserves_market_language():
    assert (
        clean(
            "<p>騰訊  $0700.HK &amp; 삼성전자</p>\u200b涨📈  -2.5% https://example.org"
        )
        == "騰訊 $0700.HK & 삼성전자 涨📈 -2.5%"
    )
    assert clean(None) == ""
    assert clean("A < B") == "A < B"


def test_reposts_and_identity():
    row = sample()
    rows = [
        row,
        {**row, "likes": 50, "collected_utc": pd.Timestamp("2026-12-26T01:00Z")},
        {**row, "post_id": "B", "text": "騰訊   STRONG earnings and growth"},
        {**row, "source": "moomoo"},
        {**row, "code": "09988"},
    ]
    kept, rejected = prepare_text(pd.DataFrame(rows[::-1]), "social", ASSETS)
    assert len(kept) == 3
    assert sorted(rejected.reason) == ["duplicate_id", "repeat_text"]
    assert kept.likes.eq(0).all() and kept.reposts.isna().all()


def test_board_only_and_invalid():
    row = sample()
    rows = [
        {**row, "matched_by": "board_only", "likes": -1},
        {**row, "post_id": "B", "published_utc": pd.NaT},
        {
            **row,
            "post_id": "C",
            "published_utc": row["collected_utc"] + pd.Timedelta(seconds=1),
        },
        {**row, "post_id": "D", "text": "  "},
    ]
    kept, rejected = prepare_text(pd.DataFrame(rows), "social", ASSETS)
    assert len(kept) == 1 and not kept.eligible.any() and kept.likes.isna().all()
    assert rejected.reason.value_counts().to_dict() == {
        "invalid_time": 2,
        "missing_content_or_id": 1,
    }


def test_news_identity_and_syndication():
    row = {
        "exchange": "HKEX",
        "code": "00700",
        "title": "Tencent rises",
        "excerpt": "# Tencent rises\nDetails",
        "url": "https://example.org/news?utm_source=ref",
        "publisher": "example.org",
        "published_utc": pd.Timestamp("2026-12-24T01:00Z"),
        "retrieved_utc": pd.Timestamp("2026-12-25T12:00Z"),
        "matched_term": "Tencent",
    }
    rows = [
        row,
        {**row, "url": "https://example.org/news#top"},
        {**row, "url": "https://other.org/news"},
        {**row, "code": "09988"},
    ]
    kept, rejected = prepare_text(pd.DataFrame(rows), "news", ASSETS)
    assert len(kept) == 2 and kept.clean_text.eq("Tencent rises Details").all()
    assert set(rejected.reason) == {"duplicate_id", "repeat_text"}


def test_close_boundary_and_holiday():
    days = schedule("HKEX", datetime(2026, 12, 30, tzinfo=UTC))[0]
    close = pd.Timestamp("2026-12-24T04:00Z")
    stamps = pd.Series(
        [close, close + pd.Timedelta(nanoseconds=1), pd.Timestamp("2026-12-26T12:00Z")]
    )
    assert assign(stamps, days).strftime("%Y-%m-%d").tolist() == [
        "2026-12-24",
        "2026-12-28",
        "2026-12-28",
    ]


def test_hindsight_is_separate():
    events, _ = prepare_text(pd.DataFrame([sample()]), "social", ASSETS)
    prices = pd.DataFrame(
        {"exchange": "HKEX", "session": DAYS.index, "close_utc": DAYS.close.array}
    )
    prices["close_utc"] = pd.to_datetime(prices.close_utc, utc=True)
    aligned = align(events, prices)
    assert aligned.publication_session.iloc[0] == pd.Timestamp("2026-12-23")
    assert aligned.observed_session.iloc[0] == pd.Timestamp("2026-12-28")
    assert set(METRICS).issubset(aligned.columns)


def test_no_timezone_guess():
    with pytest.raises(TypeError, match="timezone"):
        utc(pd.Series([pd.Timestamp("2026-12-24")]))


def test_offline_join_with_pending(tmp_path, monkeypatch):
    from sentiment_agent.prepare import dataset

    root = tmp_path / "data/processed"
    root.mkdir(parents=True)
    monkeypatch.setattr(dataset, "load_assets", lambda _: ASSETS.iloc[:1])
    bars = (
        DAYS.tail(2)
        .rename(columns={"open": "open_utc", "close": "close_utc"})
        .reset_index(names="session")
    )
    bars["available_utc"] = bars.close_utc + pd.Timedelta(minutes=15)
    bars = bars.assign(
        code="00700",
        exchange="HKEX",
        price_symbol="0700.HK",
        currency="HKD",
        open=100,
        high=102,
        low=98,
        close=101,
        volume=3000,
        source="yahoo",
        close_disagreement=False,
        stock_splits=0,
        dividends=0,
        action_flag=False,
    )
    bars.to_parquet(root / "prices.parquet", index=False)
    observed = {**sample(), "collected_utc": pd.Timestamp("2026-12-24T03:00Z")}
    pd.DataFrame([observed]).to_parquet(root / "social_posts.parquet", index=False)
    news = {
        "exchange": "HKEX",
        "code": "00700",
        "title": "Tencent rises",
        "excerpt": "news",
        "url": "https://example.org/news",
        "publisher": "example.org",
        "matched_term": "Tencent",
        "published_utc": pd.Timestamp("2026-12-23T06:00Z"),
        "retrieved_utc": pd.Timestamp("2026-12-26T01:00Z"),
    }
    pd.DataFrame([news]).to_parquet(root / "news.parquet", index=False)
    frames = dataset.build(tmp_path)
    assert frames["sessions"].social_count.isna().tolist() == [True, False]
    assert frames["sessions"].social_count.iloc[1] == 1
    assert frames["sessions"].news_count.isna().all()
    assert frames["pending_events"].kind.tolist() == ["news"]
    assert frames["observed_events"].kind.tolist() == ["social"]
    assert not set(METRICS).intersection(frames["publication_events"])
    assert frames["publication_events"].publication_session.nunique() == 1
