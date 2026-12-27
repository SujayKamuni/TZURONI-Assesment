from datetime import UTC, datetime, timedelta
from types import SimpleNamespace as Obj
from unittest.mock import Mock

import pytest

from sentiment_agent.config import load_assets
from sentiment_agent.ingest.social import CAP, StopPilot, inputs, normalize, pilot


@pytest.fixture
def stock():
    return next(a for a in load_assets().itertuples() if a.code == "005930")


@pytest.fixture
def client():
    api = Mock()
    user = api.user.return_value
    user.get.return_value = Obj(is_paying=False, plan=Obj(
        id="Free", monthly_usage_credits_usd=5, monthly_base_price_usd=0))
    user.limits.return_value = Obj(limits=Obj(max_monthly_usage_usd=5),
                                   current=Obj(monthly_usage_usd=0))
    actor = api.actor.return_value
    actor.get.return_value = Obj(pricing_infos=[Obj(
        pricing_model="PAY_PER_EVENT", started_at=datetime(2020, 1, 1, tzinfo=UTC))])
    actor.call.return_value = Obj(id="run", status="SUCCEEDED", usage_total_usd=0.01,
                                  build_id="sample", default_dataset_id="test")
    api.dataset.return_value.list_items.return_value = Obj(items=[])
    return api


@pytest.mark.parametrize("reason", ["paid", "empty", "high_limit", "uncapped"])
def test_block_run(reason, client, stock, tmp_path):
    user = client.user.return_value
    if reason == "paid":
        user.get.return_value.plan.id = "Starter"
    elif reason == "empty":
        user.limits.return_value.current.monthly_usage_usd = 4.99
    elif reason == "high_limit":
        user.limits.return_value.limits.max_monthly_usage_usd = 6
    else:
        client.actor.return_value.get.return_value.pricing_infos = []
    with pytest.raises(StopPilot):
        pilot(client, "naver", stock, tmp_path)
    client.actor.return_value.call.assert_not_called()


def test_sample_capped_once(client, stock, tmp_path):
    pilot(client, "naver", stock, tmp_path)
    with pytest.raises(StopPilot):
        pilot(client, "naver", stock, tmp_path)
    call = client.actor.return_value.call
    call.assert_called_once()
    assert call.call_args.kwargs["max_total_charge_usd"] == CAP
    assert call.call_args.kwargs["run_input"]["maxResults"] == 5
    assert call.call_args.kwargs["force_permission_level"] == "LIMITED_PERMISSIONS"
    assert len(list(tmp_path.glob("*/posts.json"))) == 1


def test_utc_window(stock):
    now = datetime(2026, 12, 25, tzinfo=UTC)
    row = {"postId": 7, "stockCode": stock.code, "writtenAt": "2026-12-24T10:00:00+09:00", "text": "삼성전자"}
    rows = [row, row, {"type": "notice"}, dict(row, stockCode="000660")]
    rows.extend(dict(row, postId=i, writtenAt=(now+timedelta(days=i)).isoformat()) for i in (-11, 1))
    posts = normalize("naver", stock, rows, now)
    assert len(posts) == 1
    assert posts[0]["published_utc"] == "2026-12-24T01:00:00+00:00"
    assert posts[0]["author_followers"] is None


def test_hong_kong():
    asset = next(load_assets().itertuples())
    now = datetime.now(UTC)
    payload = inputs("lihkg", asset, now)
    assert {"騰訊", "00700", "$00700"} <= set(payload["keywords"])
    assert not payload["aiLabels"] and not payload["proxyConfiguration"]["useApifyProxy"]
    row = {"thread_id": "7", "created_at": now.isoformat(), "title": "騰訊", "like_count": 0}
    result = normalize("lihkg", asset, [row], now)[0]
    assert result["title_only"] and result["likes"] == 0
