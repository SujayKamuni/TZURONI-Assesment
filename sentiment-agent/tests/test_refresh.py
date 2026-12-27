from decimal import Decimal
from unittest.mock import Mock

import pytest

from sentiment_agent import refresh
from sentiment_agent.config import Credentials


@pytest.mark.parametrize("amount", [None, Decimal("NaN"), Decimal("0.039")])
def test_no_live_actions_before_confirmation(monkeypatch, amount):
    fetch = Mock()
    monkeypatch.setattr(refresh.prices, "run", fetch)
    with pytest.raises(refresh.news.NewsStop):
        refresh.refresh("all", amount)
    fetch.assert_not_called()


def test_price_refresh_avoids_credentialed_services(monkeypatch):
    fetch, rebuild, actor, news = Mock(), Mock(), Mock(), Mock()
    monkeypatch.setattr(refresh.prices, "run", fetch)
    monkeypatch.setattr(refresh, "rebuild", rebuild)
    monkeypatch.setattr(refresh.collect, "run_job", actor)
    monkeypatch.setattr(refresh.news, "run", news)
    refresh.refresh("prices")
    fetch.assert_called_once_with("fetch")
    rebuild.assert_called_once()
    actor.assert_not_called()
    news.assert_not_called()


def test_refresh_free_ceiling(monkeypatch):
    monkeypatch.setattr(Credentials, "load", lambda: Credentials("mock", "mock"))
    monkeypatch.setattr(refresh, "ApifyClient", Mock())
    monkeypatch.setattr(refresh, "free_balance", lambda _: Decimal("0.30"))
    fetch = Mock()
    monkeypatch.setattr(refresh.prices, "run", fetch)
    with pytest.raises(refresh.StopPilot):
        refresh.refresh("all", Decimal("0.50"))
    fetch.assert_not_called()


def test_incomplete_run_never_auto_retries(tmp_path):
    with pytest.raises(refresh.StopPilot):
        refresh.complete(tmp_path)
    (tmp_path / "raw.json").write_text("[]")
    (tmp_path / "run.json").write_text('{"status":"TIMED-OUT"}')
    with pytest.raises(refresh.StopPilot):
        refresh.complete(tmp_path)
    (tmp_path / "run.json").write_text('{"status":"SUCCEEDED"}')
    assert refresh.complete(tmp_path)
