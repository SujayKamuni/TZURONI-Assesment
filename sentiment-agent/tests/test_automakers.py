"""Only local fixtures and saved, derived results. No data collection."""

from datetime import UTC, datetime

import numpy as np
import pandas as pd
import pytest
from test_preopen import sample

from sentiment_agent.config import ROOT
from sentiment_agent.ingest.collect import telegram_input
from sentiment_agent.ingest.confirmation import after_market, regular
from sentiment_agent.ingest.supplement import extract
from sentiment_agent.models.automakers import selected_model
from sentiment_agent.models.preopen import walk

REPORTS = ROOT / "reports"


def test_peer_quotes_are_time_bounded_and_fall_back():
    panel, us = sample()
    for i, symbol in enumerate(["TM", "HMC"]):
        us[symbol] = 90.0 + np.sin(i + np.arange(len(us)))
        us[symbol + "_open"] = 90.0
    t = panel.iloc[125]

    def forecast():
        return walk(panel, us, [t.target_session], motor=True).iloc[0]

    row = forecast()
    assert row.method == "auto peers"
    us.loc[us.us_available > t.cutoff, ["TM", "HMC"]] = 1000.0
    panel.loc[panel.label_time > t.cutoff, "actual_return"] = 0.10
    assert forecast().preopen_close == row.preopen_close
    us.loc[125, "TM"] = np.nan
    plain = walk(panel, us, [t.target_session]).iloc[0]
    assert forecast().method == "funds"
    assert forecast().preopen_close == plain.preopen_close
    with pytest.raises(ValueError, match="limited"):
        walk(panel.assign(code="005930"), us, [t.target_session], motor=True)


def test_after_market_date_and_instrument():
    row = {
        "itemCode": "000270",
        "overMarketPriceInfo": {
            "tradingSessionType": "AFTER_MARKET",
            "overMarketStatus": "CLOSE",
            "localTradedAt": "2026-12-24T20:00:00+09:00",
            "overPrice": "111,900",
        },
    }
    assert after_market(row, "000270")["after_price"] == 111900
    assert after_market(row, "005930") is None
    row["overMarketPriceInfo"]["overMarketStatus"] = "OPEN"
    assert after_market(row, "000270") is None


def test_public_regular_table_must_match_first_page():
    body = """<title>Kia (KRX:000270)</title>
    <table><thead><tr><th>Date</th><th>Close</th></tr></thead>
    <tbody><tr><td>Dec 24, 2026</td><td>111,500</td></tr></tbody></table>
    <script>const s={cols:["t","o","h","l","c","a","v"],v:[["2026-12-24","2026-12-23"],[1,1],[2,2],[1,1],[111500,109900],[3,3],[9,9]]}</script>"""
    assert regular(body, "000270") == {"2026-12-24": 111500, "2026-12-23": 109900}
    with pytest.raises(ValueError):
        regular(body, "005930")
    with pytest.raises(ValueError):
        regular(body.replace("111,500", "110,300"), "000270")


def test_public_counts_exclude_unrelated_or_private_posts():
    now = datetime(2026, 12, 26, tzinfo=UTC)
    row = {
        "created_at": "2026-12-20T12:00Z",
        "visibility": "public",
        "content": "Kia electric vehicles",
        "url": "https://example.org/post/5",
        "tags": [{"name": "KIA"}],
        "account": {"followers_count": 8},
        "reblogs_count": 0,
    }

    def check(**changes):
        return extract(dict(row, **changes), "000270", "kia", now)

    good = check()
    assert (
        good["author_followers"] == 8 and good["reposts"] == 0 and good["likes"] is None
    )
    assert check(reblogs_count=-1)["reposts"] is None
    assert check(content="Kia ora") is None
    assert check(visibility="direct") is None
    assert check(created_at="2026-12-30T12:00Z") is None
    assert check(created_at="2026-12-01T12:00Z") is None
    assert check(reblog={"id": "1"}) is None
    assert check(sensitive=True) is None
    assert not set(good) & {"account", "text", "content"}


def test_telegram_expansion_caps():
    for m in ["hk", "kr"]:
        cfg = telegram_input(market=m)
        assert len(cfg["startUrls"]) == cfg["maxPagesPerCrawl"] == 8
        assert cfg["respectRobotsTxtFile"] and cfg["maxConcurrency"] == 1
        assert all(x["url"].startswith("https://t.me/s/") for x in cfg["startUrls"])


def read(name):
    return pd.read_csv(REPORTS / (name + ".csv"), dtype={"code": str})


@pytest.mark.skipif(
    not (REPORTS / "selected_summary.csv").exists(), reason="No peer comparison cached"
)
def test_peer_summary_matches_paired_predictions():
    orig = read("preopen_predictions")
    peer = read("automaker_predictions")
    assert not peer.duplicated(["code", "target_session"]).any()
    fits = peer[peer.method == "auto peers"]
    for field in ["us_available_utc", "last_label_utc"]:
        assert (
            pd.to_datetime(fits[field], utc=True)
            <= pd.to_datetime(fits.cutoff_utc, utc=True)
        ).all()
    selected = selected_model(orig, peer)
    assert selected.loc[selected.code.ne("000270"), "version"].eq("original").all()
    latest = selected.query("period=='test'")
    metrics = (
        read("selected_summary").query("period=='test' and exchange=='Both'").iloc[0]
    )
    assert metrics.predictions == len(latest)
    assert (
        metrics.preopen_hits
        == np.sign(latest.actual_return).eq(np.sign(latest.preopen_return)).sum()
    )
    assert metrics.preopen_mae_bps == pytest.approx(
        (latest.actual_return - latest.preopen_return).abs().mean() * 1e4
    )
    bad = peer.copy()
    bad.loc[bad.period.eq("test"), "baseline_close"] += 1
    with pytest.raises(ValueError, match="benchmark"):
        selected_model(orig, bad)
    for row in read("automaker_metrics").itertuples():
        part = peer[(peer.code == row.code) & (peer.period == row.period)]
        assert row.auto_hits == part.auto_hit.sum()
        assert row.auto_mae_bps == pytest.approx(part.auto_bps.mean())


@pytest.mark.skipif(
    not (REPORTS / "krx_confirmation.csv").exists(), reason="No price evidence"
)
def test_old_corrections_and_supplement_separation():
    audit = read("price_audit")
    fixed = audit[audit.confirmed_correction]
    assert (fixed.close == fixed.reference_close).all()
    assert (fixed.yahoo_close != fixed.close).all()
    proofs = pd.read_csv(ROOT / "config/krx_confirmed.csv", dtype={"code": str})
    both = fixed.merge(proofs, on=["code", "session"], validate="one_to_one")
    assert len(both) == len(fixed) and (both.close == both.regular_close).all()
    social = read("source_coverage")
    assert not social.source.eq("Mastodon").any()
    posts = social[social.source.ne("Exa news")].groupby("code")["items"].sum()
    for row in read("market_overview").itertuples():
        assert posts[row.code] == row.mentions
        if row.model.startswith("Auto peers"):
            assert row.code == "000270"
            assert row.forecast_close == pytest.approx(
                row.peer_adjusted_close
                if pd.notna(row.peer_adjusted_close)
                else row.peer_preopen_close
            )
