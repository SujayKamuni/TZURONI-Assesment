import numpy as np
import pandas as pd
import pytest

from sentiment_agent.config import ROOT, load_assets
from sentiment_agent.features.overnight import domestic, features
from sentiment_agent.ingest import overnight
from sentiment_agent.ingest.collect import telegram_input
from sentiment_agent.ingest.export import convert
from sentiment_agent.models.comparison import pooled_metrics
from sentiment_agent.models.preopen import issue, track, walk
from sentiment_agent.models.research import summarize_text


def sample():
    dates = pd.date_range("2025-01-02", periods=150, freq="B")
    midnight = dates.tz_localize("UTC")
    prices = pd.DataFrame(
        {
            "exchange": "KRX",
            "code": "000270",
            "session": dates,
            "stock_splits": 0.0,
            "open_utc": midnight,
            "close_utc": midnight + pd.Timedelta(hours=6),
            "available_utc": midnight + pd.Timedelta(hours=7),
            "close": 100 + np.sin(np.arange(len(dates))),
            "volatility_20": 0.02,
            "currency": "KRW",
        }
    )
    proxy = pd.DataFrame(
        {
            "us_close": midnight + pd.Timedelta(hours=21),
            "us_available": midnight + pd.Timedelta(hours=21, minutes=30),
            "EWY": 100 + np.cos(np.arange(len(dates))),
            "EWY_open": 100.0,
            "SOXX": 95.0 + np.sin(np.arange(len(dates))),
            "SOXX_open": 96.0,
        }
    )
    return domestic(prices, False), proxy


def test_asof_and_future_mutation():
    stock, us = sample()
    t = stock.iloc[120]
    expected = walk(stock, us, [t.target_session]).iloc[0]
    assert expected.train_rows >= 90
    assert expected.us_available_utc <= t.cutoff < expected.target_open_utc
    assert expected.last_label_utc <= expected.cutoff_utc
    stock.loc[120:, "actual_return"] = 0.13
    stock.loc[121:, "close"] = 200
    us.loc[us.us_available > t.cutoff, ["EWY", "SOXX"]] = 300.0
    new = walk(stock, us, [t.target_session]).iloc[0]
    assert new.preopen_close == expected.preopen_close
    stock.loc[119, "label_time"] = t.target_open
    late = walk(stock, us, [t.target_session]).iloc[0]
    assert late.train_rows == expected.train_rows - 1


def test_no_post_cutoff_proxy_or_holiday_leak():
    stock, us = sample()
    target = stock.iloc[119]
    us.loc[119, "us_available"] = target.cutoff + pd.Timedelta(seconds=1)
    linked, _, _ = features(stock, us)
    assert linked.iloc[119].us_available == us.iloc[118].us_available
    result = walk(stock, us, [target.target_session]).iloc[0]
    assert result.train_rows == 0 and result.preopen_close == target.close
    assert result.preopen_return == 0


def test_public_telegram_filters():
    assets = list(load_assets().itertuples())
    end = pd.Timestamp("2026-12-26T12:00Z")
    row = {
        "writtenAt": end.isoformat(),
        "stockCode": "00700",
        "channel": "example",
        "postId": "example/123",
        "text": "腾讯公司",
        "url": "https://t.me/example/123",
        "channelSubscribers": 5000,
        "forwarded": True,
        "views": 2400,
    }
    records = list(convert(row, "telegram", assets, end, end, "example"))
    assert len(records) == 1 and records[0]["channel_subscribers"] == 5000
    assert records[0]["author_followers"] is None and records[0]["reposts"] is None
    for bad in [
        {"text": "test\n腾讯新闻 | HKEPC Hardware\n🌸 科技圈"},
        {"stockCode": "01810"},
        {"url": "https://other.example"},
    ]:
        assert not list(
            convert({**row, **bad}, "telegram", assets, end, end, "example")
        )
    for extra in (False, True):
        payload = telegram_input(extra)
        assert all(r["url"].startswith("https://t.me/s/") for r in payload["startUrls"])
        assert payload["respectRobotsTxtFile"] and payload["maxPagesPerCrawl"] <= 8


def test_live_freeze_and_late_us_cache(tmp_path):
    stock, us = sample()
    cutoff = stock.cutoff.iloc[-1]
    now = cutoff - pd.Timedelta(minutes=1)
    when = now - pd.Timedelta(minutes=10)
    stock.loc[stock.index[-1], ["actual_close", "actual_return"]] = np.nan
    events = pd.DataFrame(
        {
            "exchange": "KRX",
            "code": "000270",
            "source": ["naver", "telegram", "telegram", "exa"],
            "kind": ["social", "social", "social", "news"],
            "eligible": True,
            "score": [0.0, 0.1, 0.2, -0.1],
            "published_utc": when,
            "observed_utc": when,
        }
    )
    assert summarize_text(events, "KRX")["sources"] == 2
    assert not issue(stock, us, events, when, tmp_path, now, now=cutoff)
    assert not issue(
        stock, us, events, when, tmp_path, when - pd.Timedelta(days=4), now=now
    )
    first = issue(stock, us, events, when, tmp_path, when, now=now)
    assert len(first) == 1 and first[0]["adjusted_close"] is not None
    assert (
        issue(stock, us, events.assign(score=1.0), when, tmp_path, when, now=now)
        == first
    )
    assert track(tmp_path, stock).iloc[0].status == "pending"
    new = stock.iloc[[-1]].assign(session=stock.target_session.iloc[-1], close=105.0)
    row = track(tmp_path, new).iloc[0]
    assert row.status == "observed"
    assert row.preopen_error_bps == pytest.approx(
        1e4 * abs(first[0]["preopen_close"] - 105) / first[0]["reference_close"]
    )
    assert row.adjusted_direction_hit == (
        first[0]["adjusted_close"] > first[0]["reference_close"]
    )
    assert (
        track(tmp_path, new.assign(stock_splits=2.0)).iloc[0].status == "split excluded"
    )


def test_completed_us_session_and_stamp(tmp_path, monkeypatch):
    # Half day, holiday, weekend and ordinary day with a 30-minute release lag.
    before = pd.Timestamp("2026-12-24T18:29:00Z")
    after = pd.Timestamp("2026-12-24T18:30:00Z")
    assert str(overnight.completed_session(before)) == "2026-12-23"
    assert str(overnight.completed_session(after)) == "2026-12-24"
    assert (
        str(overnight.completed_session(pd.Timestamp("2026-12-28T21:29:00Z")))
        == "2026-12-24"
    )
    assert (
        str(overnight.completed_session(pd.Timestamp("2026-12-28T21:30:00Z")))
        == "2026-12-28"
    )
    downloads = []

    def fake(folder, symbol, start, end, currency):
        folder.mkdir(exist_ok=True, parents=True)
        downloads.append((folder.name, symbol, end))

    monkeypatch.setattr(overnight, "download", fake)

    class Clock:
        now = staticmethod(lambda _tz: before)
        fromisoformat = staticmethod(pd.Timestamp)

    monkeypatch.setattr(overnight, "datetime", Clock)
    overnight.fetch("us", tmp_path)
    assert downloads[-1][2] == "2026-12-24"
    Clock.now = staticmethod(lambda _tz: after)
    overnight.fetch("us", tmp_path)
    overnight.fetch("us", tmp_path)
    assert len(downloads) == 2 * len(overnight.US)
    assert downloads[-1][2] == "2026-12-25"


def test_date_block_ranges_are_reproducible():
    dates = pd.date_range("2026-01-01", periods=30)
    data = pd.DataFrame(
        {
            "period": "test",
            "exchange": "HKEX",
            "target_session": dates,
            "preopen_close": 101.0,
            "price_close": 99.0,
            "actual_close": 102.0,
            "reference_close": 100.0,
            "train_rows": 100,
        }
    )
    # Opposite hits in each same-day pair should have zero within-date sampling variation.
    rows = pd.concat([data, data.assign(preopen_close=99.0)], ignore_index=True)
    summary = pooled_metrics(rows, repeats=100)
    assert summary.direction_pct_low.eq(50).all()
    assert summary.direction_pct_high.eq(50).all()
    assert summary.gain_bps.eq(0).all()
    assert summary.dates.eq(30).all()
    pd.testing.assert_frame_equal(
        summary, pooled_metrics(rows.sample(frac=1, random_state=1), repeats=100)
    )


@pytest.mark.skipif(
    not (ROOT / "reports/preopen_metrics.csv").exists(),
    reason="No pre-open evaluation cache",
)
def test_saved_metrics_and_dates():
    result = pd.read_csv(ROOT / "reports/preopen_predictions.csv", dtype={"code": str})
    summary = pd.read_csv(ROOT / "reports/preopen_metrics.csv", dtype={"code": str})
    active = result[result.train_rows > 0]
    for field in ["last_label_utc", "us_available_utc"]:
        assert (
            pd.to_datetime(active[field], utc=True)
            <= pd.to_datetime(active.cutoff_utc, utc=True)
        ).all()
    assert (
        pd.to_datetime(active.cutoff_utc, utc=True)
        < pd.to_datetime(active.target_open_utc, utc=True)
    ).all()
    assert not result.duplicated(["period", "exchange", "code", "target_session"]).any()
    assert set(result.query("period=='2024 check'").target_session).isdisjoint(
        result.query("period=='test'").target_session
    )
    for r in summary.itertuples():
        g = result[(result.code == r.code) & (result.period == r.period)]
        assert r.n == len(g)
        assert (g.preopen_close - g.actual_close).abs().mean() == pytest.approx(
            r.preopen_mae
        )
        assert (
            np.sign(g.preopen_close - g.reference_close)
            .eq(np.sign(g.actual_return))
            .sum()
            == r.preopen_hits
        )
    original = pd.read_csv(ROOT / "reports/final_test.csv", dtype={"code": str})
    check = summary.loc[summary.period == "test"].merge(
        original, on="code", validate="one_to_one"
    )
    assert np.allclose(check.original_mae, check.price_mae)
    assert np.allclose(check.original_direction, check.direction_pct)
    assert np.allclose(check.no_change_mae, check.baseline_price_mae)
