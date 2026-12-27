import numpy as np
import pandas as pd
import pytest

from sentiment_agent.features.engineering import PRICE_INPUTS, TEXT_INPUTS
from sentiment_agent.models.forecast import archive, forecast_stock, next_target


def sample():
    dates = pd.bdate_range("2026-01-01", periods=90)
    rng = np.random.default_rng(9)
    frame = pd.DataFrame(rng.normal(size=(90, 18)), columns=PRICE_INPUTS + TEXT_INPUTS)
    times = dates.tz_localize("UTC") + pd.Timedelta(hours=8)
    return frame.assign(
        session=dates,
        exchange="HKEX",
        code="00700",
        currency="HKD",
        close=100.0,
        action_flag=False,
        close_utc=times,
        available_utc=times + pd.Timedelta(minutes=15),
        price_ready=True,
        enhanced_ready=True,
        target_session=dates.to_series().shift(-1).array,
        target_available_utc=times.to_series().shift(-1).array
        + pd.Timedelta(minutes=15),
        target_return=frame.social_score * 0.01,
    )


def test_cutoff_and_training_scaler():
    frame = sample()
    day = frame.session[75]
    frame.loc[70, "target_available_utc"] = frame.available_utc[80]
    expected, models = forecast_stock(frame, day)
    assert expected["price_rows"] == 74
    assert models["price"]["mean"] == pytest.approx(
        frame.iloc[:75].drop(70)[PRICE_INPUTS].mean().tolist()
    )
    frame.loc[75:, "target_return"] = 999.0
    frame.loc[70, "target_return"] = 999.0
    frame.loc[76:, PRICE_INPUTS + TEXT_INPUTS] = 999.0
    assert forecast_stock(frame, day) == (expected, models)


def test_comparison_uses_same_rows():
    frame = sample()
    frame.loc[:7, "social_score"] = np.nan
    result, models = forecast_stock(frame, frame.session[75])
    assert result["price_rows"] == 75 and result["paired_rows"] == 67
    assert (
        models["matched_price"]["mean"]
        == models["enhanced"]["mean"][: len(PRICE_INPUTS)]
    )
    assert models["price"]["inputs"] == PRICE_INPUTS
    assert result["enhanced_close"] == 100 * (1 + result["enhanced_return"])
    assert result["no_change_close"] == 100
    frame.loc[75, "news_score"] = np.nan
    result, models = forecast_stock(frame, frame.session[75])
    assert result["enhanced_close"] is None and set(models) == {"price"}


def test_short_history():
    frame = sample()
    result, models = forecast_stock(frame, frame.session[30])
    assert not models and result["price_status"] == "insufficient history"
    assert result["no_change_close"] == 100


@pytest.mark.parametrize("market,hour", [("HKEX", 4), ("KRX", 6)])
def test_holiday_and_stale_target(market, hour):
    available = pd.Timestamp("2026-12-24", tz="UTC") + pd.Timedelta(
        hours=hour, minutes=45
    )
    session, target, close = next_target(
        market, available, pd.Timestamp("2026-12-26", tz="UTC")
    )
    assert session == pd.Timestamp("2026-12-24") and target == pd.Timestamp(
        "2026-12-28"
    )
    with pytest.raises(ValueError, match="already closed"):
        next_target(market, available, close)


def test_first_forecast_preserved(tmp_path):
    path = tmp_path / "issued.json"
    assert (
        archive(path, [{"price": 1}]) == archive(path, [{"price": 2}]) == [{"price": 1}]
    )
