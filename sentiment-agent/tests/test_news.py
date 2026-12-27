from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import Mock

import pandas as pd
import pytest
from exa_py.api import CostDollars, Result, SearchResponse

from sentiment_agent.ingest import news

NOW = datetime(2026, 12, 25, 10, tzinfo=UTC)


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setattr(
        news.Credentials, "load", lambda: news.Credentials(exa_api_key="offline-secret")
    )
    factory = Mock()
    monkeypatch.setattr(news, "Exa", factory)
    search = factory.return_value.search
    search.return_value = SearchResponse(
        resolved_search_type="lite",
        auto_date=None,
        results=[
            Result(
                url="https://example.org/a?utm_source=test",
                id="1",
                title="Company news",
                published_date="2026-12-25T12:00:00+09:00",
                highlights=["Excerpt"],
            ),
            Result(
                url="https://example.org/a",
                id="2",
                title="Duplicate",
                published_date=NOW.isoformat(),
            ),
            Result(url="https://example.org/b", id="3", title="No date"),
            Result(
                url="https://example.org/c",
                id="4",
                title="Old",
                published_date=(NOW - timedelta(days=11)).isoformat(),
            ),
            Result(
                url="https://example.org/d",
                id="5",
                title="Future",
                published_date=(NOW + timedelta(hours=1)).isoformat(),
            ),
        ],
        cost_dollars=CostDollars(total=0.004),
    )
    return search


def test_preview_and_budget(api, tmp_path, capsys):
    news.run("preview", None, NOW, tmp_path)
    assert "offline-secret" not in capsys.readouterr().out
    for balance in (None, Decimal("0.001"), Decimal("NaN")):
        with pytest.raises(news.NewsStop):
            news.run("pilot", balance, NOW, tmp_path)
    api.assert_not_called()


def test_pilot_reuse_and_export(api, tmp_path):
    news.run("pilot", Decimal(1), NOW, tmp_path)
    assert api.call_count == 2
    assert api.call_args.kwargs["category"] == "news"
    assert api.call_args.kwargs["type"] == "lite"
    assert api.call_args.kwargs["num_results"] == 10
    df = pd.read_parquet(tmp_path / "data/processed/news_pilot.parquet")
    assert set(df.code) == news.PILOT and len(df) == 2
    assert df.published_utc.dt.hour.tolist() == [3, 3]
    assert df.url.tolist() == ["https://example.org/a"] * 2
    news.run("all", Decimal(1), NOW, tmp_path)
    news.run("replay", None, NOW + timedelta(days=12), tmp_path, replay_date=NOW.date())
    assert len(pd.read_parquet(tmp_path / "data/processed/news.parquet")) == 10
    with pytest.raises(news.NewsStop):
        news.run("all", Decimal(1), NOW, tmp_path, replay_date=NOW.date())
    assert api.call_count == 10
    assert all(
        b"offline-secret" not in f.read_bytes()
        for f in tmp_path.rglob("*")
        if f.is_file()
    )


def test_unexpected_price_stops(api, tmp_path):
    api.return_value.cost_dollars = CostDollars(total=1)
    with pytest.raises(news.NewsStop):
        news.run("pilot", Decimal(1), NOW, tmp_path)
    api.assert_called_once()


def test_failed_attempt_not_repeated(api, tmp_path):
    api.side_effect = TimeoutError()
    with pytest.raises(TimeoutError):
        news.run("pilot", Decimal(1), NOW, tmp_path)
    with pytest.raises(news.NewsStop):
        news.run("pilot", Decimal(1), NOW, tmp_path)
    api.assert_called_once()
