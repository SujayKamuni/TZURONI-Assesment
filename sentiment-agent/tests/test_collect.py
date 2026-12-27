import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

import pandas as pd
import pytest

from sentiment_agent.config import load_assets
from sentiment_agent.ingest import collect
from sentiment_agent.ingest.export import convert, export
from sentiment_agent.ingest.social import SOURCES as collect_sources
from sentiment_agent.ingest.social import StopPilot

NOW = datetime(2026, 12, 25, 10, tzinfo=UTC)
ASSETS = list(load_assets().itertuples())


def post(**fields):
    return dict(
        {
            "stockCode": "00700",
            "postId": "1",
            "writtenAt": NOW.isoformat(),
            "text": "FollowTencent stockDisclaimer: footer",
            "likes": 0,
        },
        **fields,
    )


def test_public_match():
    rows = list(convert(post(), "moomoo", ASSETS, NOW, NOW, "sample"))
    assert rows[0]["text"] == "Tencent stock" and rows[0]["likes"] == 0
    assert rows[0]["author_followers"] is None
    assert not list(
        convert(post(text="Giveaway"), "moomoo", ASSETS, NOW, NOW, "sample")
    )
    assert not list(
        convert(post(text="$TENCENT (00700.HK)$"), "moomoo", ASSETS, NOW, NOW, "sample")
    )
    rows = list(convert(post(text="騰訊同小米"), "lihkg", ASSETS, NOW, NOW, "sample"))
    assert {r["code"] for r in rows} == {"00700", "01810"}


@pytest.mark.parametrize(
    "stamp",
    [
        "bad",
        "2026-12-25T10:00:00",
        (NOW - timedelta(days=10)).isoformat(),
        (NOW + timedelta(seconds=1)).isoformat(),
    ],
)
def test_window(stamp):
    assert not list(
        convert(post(writtenAt=stamp), "moomoo", ASSETS, NOW, NOW, "sample")
    )


def test_replay(tmp_path):
    for job in ["moomoo-main", "moomoo-hk", "daum-main"]:
        folder = tmp_path / f"2026-12-25-{job}"
        folder.mkdir()
        (folder / "run.json").write_text(
            json.dumps({"status": "SUCCEEDED", "finished": NOW.isoformat()})
        )
        result = (
            post(stockCode="005930", text="other") if job == "daum-main" else post()
        )
        (folder / "raw.json").write_text(json.dumps([result]))
    posts, summary = export(NOW, tmp_path, tmp_path, tmp_path)
    assert (
        len(summary) == sum(len(collect_sources[a.exchange]) for a in ASSETS)
        and len(posts) == 2
    )
    assert summary.explicit_mentions.sum() == 1
    assert set(pd.read_parquet(tmp_path / "social_posts.parquet").code) == {
        "00700",
        "005930",
    }


def test_account_reserve(monkeypatch, tmp_path):
    client = Mock()
    client.actor.return_value.get.return_value = SimpleNamespace(
        id="moJRLRc85AitArpNN", pricing_infos=[]
    )
    monkeypatch.setattr(collect, "RAW", tmp_path)
    monkeypatch.setattr(collect, "free_balance", lambda c: Decimal("0.20"))
    with pytest.raises(StopPilot):
        collect.collect(client, "web", collect.WEB, {}, None)
    client.actor.return_value.call.assert_not_called()


def test_web_limits():
    with pytest.raises(StopPilot):
        collect.web_input("daum", ["005930"], pages=10)
    payload = collect.web_input("daum", ["005930"])
    assert payload["respectRobotsTxtFile"] and not payload["maxRequestRetries"]
    assert "2-005930" in payload["startUrls"][0]["url"]
