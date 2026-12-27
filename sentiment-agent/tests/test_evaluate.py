import json

import pandas as pd
import pytest
from test_forecast import sample

from sentiment_agent.models import forecast
from sentiment_agent.models.evaluate import FOLDS, backtest, summarize, track


def panel():
    frame = sample()
    frame["stock_splits"] = 0.0
    frame["target_return"] = 0.0
    return frame


def test_daily_expansion_and_common_folds():
    a = panel()
    data = backtest(pd.concat([a, a.assign(code="00005")]), block=2)
    assert data.groupby("target_session").fold.nunique().eq(1).all()
    assert data.groupby("fold").size().eq(4).all()
    assert data.fold.unique().tolist() == FOLDS
    assert data.price_rows.tolist() == list(range(81, 89)) * 2
    assert (data.last_training_label_utc <= data.cutoff_utc).all()
    assert (data.cutoff_utc < data.target_available_utc).all()
    assert summarize(data).n.eq(2).all()


def test_metrics_and_pending():
    frame = panel()
    frame["enhanced_ready"] = False
    data = backtest(frame, block=2).tail(2).copy()
    data["actual_close"] = [110.0, 95.0]
    data["actual_return"] = [0.1, -0.05]
    data["price_close"] = [108.0, 101.0]
    data["price_return"] = [0.08, 0.01]
    report = summarize(data).set_index("model")
    row = report.loc["price"]
    assert row.price_mae == 4 and row.baseline_price_mae == 7.5
    assert row.mae_improvement == 3.5
    assert row.direction_pct == 50
    assert row.return_mae_bps == pytest.approx(400)
    assert report.loc["enhanced", "status"] == "pending"
    assert pd.isna(report.loc["enhanced", "price_mae"])


def test_invalid_forecast_is_counted(monkeypatch):
    def reject(*args):
        raise forecast.InvalidReturn

    monkeypatch.setattr(forecast, "fit_ridge", reject)
    report = summarize(backtest(panel(), block=1))
    assert report.n.eq(0).all() and report.invalid_returns.eq(1).all()


def test_forward_tracking(tmp_path):
    frame = panel()
    row, _ = forecast.forecast_stock(frame, frame.session[80])
    row.update(
        target_session=str(frame.session[81].date()),
        issued_utc=row["cutoff_utc"],
        target_close_utc=frame.close_utc[81].isoformat(),
    )
    path = tmp_path / "issued.json"
    path.write_text(json.dumps([{"forecast": row}]))
    assert track(tmp_path, frame.iloc[:81]).status[0] == "pending"
    assert track(tmp_path, frame).price_abs_error[0] == 0
    row["issued_utc"] = row["target_close_utc"]
    path.write_text(json.dumps([{"forecast": row}]))
    with pytest.raises(ValueError, match="issue time"):
        track(tmp_path, frame)
