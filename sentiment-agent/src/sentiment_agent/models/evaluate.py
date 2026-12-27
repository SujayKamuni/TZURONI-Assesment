"""Daily expanding-window backtests and separate tracking of issued forecasts."""

import json

import numpy as np
import pandas as pd

from ..config import ROOT, load_assets
from ..features.engineering import INDEX, outcomes
from ..prepare.dataset import KEY
from .forecast import forecast_stock

FOLDS = ["validation_1", "validation_2", "validation_3", "test"]
BLOCK = 60


def backtest(panel, block=BLOCK):
    rows = []
    for exchange, market in panel.groupby("exchange"):
        dates = market.session.drop_duplicates().sort_values().tolist()
        if len(dates) <= block * len(FOLDS):
            raise ValueError(f"{exchange} needs more history for four blocks")
        targets = dates[-block * len(FOLDS) :]
        for _, stock in market.groupby(KEY):
            stock = stock.sort_values("session")
            if stock.session.tolist() != dates:
                raise ValueError("Stock sessions differ within exchange")
            for i, target in enumerate(targets):
                pos = len(stock) - len(targets) + i
                origin = stock.iloc[pos - 1]
                prediction, models = forecast_stock(stock, origin.session)
                actual = stock.iloc[pos]
                if actual.available_utc <= origin.available_utc:
                    raise ValueError("Non-increasing price availability")
                prediction.update(
                    fold=FOLDS[i // block],
                    target_session=str(target.date()),
                    target_available_utc=actual.available_utc.isoformat(),
                    actual_close=float(actual.close),
                    actual_return=origin.target_return,
                    target_action=bool(actual.action_flag),
                    split=bool(actual.stock_splits),
                    last_training_label_utc=models.get("price", {}).get(
                        "last_label_utc"
                    ),
                )
                prediction["extreme_price_return"] = (
                    prediction["price_return"] is not None
                    and abs(prediction["price_return"]) >= 0.5
                )
                rows.append(prediction)
    return pd.DataFrame(rows).replace({"unvalidated": "simulated"})


def summarize(results):
    rows = []
    for key, group in results.groupby([*KEY, "currency", "fold"], sort=False):
        for model, baseline in [
            ("price", "no_change"),
            ("matched_price", "no_change"),
            ("enhanced", "matched_price"),
        ]:
            valid = group.dropna(
                subset=["actual_return", model + "_close", baseline + "_close"]
            )
            row = dict(zip(["exchange", "code", "currency", "fold"], key, strict=True))
            row.update(
                model=model,
                baseline=baseline,
                scheduled=len(group),
                invalid_returns=group[model + "_status"].eq("invalid return").sum(),
                extreme_returns=group[model + "_return"]
                .astype(float)
                .abs()
                .ge(0.5)
                .sum(),
                n=len(valid),
                start=group.target_session.min(),
                end=group.target_session.max(),
                status="scored" if len(valid) else "pending",
            )
            if len(valid):
                actual = valid.actual_return
                estimate = valid[model + "_return"].astype(float)
                base = (
                    valid[baseline + "_close"] / valid.reference_close - 1
                    if baseline == "no_change"
                    else valid[baseline + "_return"].astype(float)
                )
                mae = (valid[model + "_close"] - valid.actual_close).abs().mean()
                baseline_mae = (
                    (valid[baseline + "_close"] - valid.actual_close).abs().mean()
                )
                row.update(
                    price_mae=mae,
                    baseline_price_mae=baseline_mae,
                    mae_improvement=baseline_mae - mae,
                    return_mae_bps=(estimate - actual).abs().mean() * 10000,
                    baseline_return_mae_bps=(base - actual).abs().mean() * 10000,
                    direction_pct=100 * (np.sign(estimate) == np.sign(actual)).mean(),
                    baseline_direction_pct=100
                    * (np.sign(base) == np.sign(actual)).mean(),
                    flat_actuals=actual.eq(0).sum(),
                    target_actions=valid.target_action.sum(),
                )
            rows.append(row)
    return pd.DataFrame(rows)


def track(folder, panel):
    rows = []
    prices = panel.set_index(INDEX)
    for path in sorted(folder.glob("*.json")):
        for entry in json.loads(path.read_text(encoding="utf-8")):
            row = entry["forecast"].copy()
            if (
                not pd.Timestamp(row["cutoff_utc"])
                <= pd.Timestamp(row["issued_utc"])
                < pd.Timestamp(row["target_close_utc"])
            ):
                raise ValueError("Invalid forecast issue time")
            key = (row["exchange"], row["code"], pd.Timestamp(row["target_session"]))
            row.update(status="pending", actual_close=None, target_action=None)
            if key in prices.index:
                actual = prices.loc[key]
                row.update(
                    actual_close=actual.close,
                    target_action=actual.action_flag,
                    status="split excluded" if actual.stock_splits else "observed",
                )
                if not actual.stock_splits:
                    for model in ["no_change", "price", "matched_price", "enhanced"]:
                        predicted = row[model + "_close"]
                        if predicted is not None:
                            row[model + "_abs_error"] = abs(predicted - actual.close)
            rows.append(row)
    return pd.DataFrame(rows)


def run(root=ROOT):
    data = root / "data/processed/features"
    reports = root / "reports"
    x = (
        pd.read_parquet(data / "sessions.parquet")
        .sort_values(INDEX)
        .reset_index(drop=True)
    )
    y = (
        pd.read_parquet(data / "targets.parquet")
        .sort_values(INDEX)
        .reset_index(drop=True)
    )
    if set(x.groupby(KEY).groups) != set(
        load_assets(root / "config/assets.csv").set_index(KEY).index
    ):
        raise ValueError("Unexpected stock universe")
    pd.testing.assert_frame_equal(outcomes(x), y, check_exact=True)
    panel = x.merge(y, on=INDEX, validate="one_to_one")
    forward = track(reports / "forecasts", panel)
    results = backtest(panel)
    metrics = summarize(results)
    test = metrics.loc[(metrics.fold == "test") & (metrics.model == "price")]
    for name, table in [
        ("walk_forward", results),
        ("validation_metrics", metrics),
        ("final_test", test),
        ("forward_tracking", forward),
    ]:
        table.to_csv(
            reports / f"{name}.csv",
            index=False,
            encoding="utf-8-sig",
            float_format="%.12g",
        )
    print(
        test[
            [
                "exchange",
                "code",
                "n",
                "start",
                "end",
                "price_mae",
                "baseline_price_mae",
                "direction_pct",
            ]
        ].to_string(index=False)
    )


if __name__ == "__main__":
    run()
