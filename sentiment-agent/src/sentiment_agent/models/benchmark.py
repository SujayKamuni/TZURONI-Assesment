"""Chronological per-stock shadow benchmark. No replacement of already issued forecasts."""

import warnings
from datetime import UTC, datetime

import numpy as np
import pandas as pd
from lightgbm import LGBMRegressor
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits
from xgboost import XGBRegressor

from ..config import ROOT
from ..features.study import ADR, BASE, EXTERNAL, TECH
from .automakers import SELECTED
from .forecast import archive

CANDIDATES = [
    "anchor",
    "ridge",
    "logistic",
    "forest",
    "xgboost",
    "lightgbm",
    "ensemble",
]
FOLDS = ["2024 selection", "2025 H1 check", "2025 H2 check", "2026 replay"]
TEST_START = pd.Timestamp("2024-01-01")
TEST_END = pd.Timestamp("2026-12-24")


def transform(train, test):
    # Median imputation and scaling are refitted only on known outcomes.
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message="All-NaN slice encountered")
        med = np.nan_to_num(np.nanmedian(train, axis=0))
    x = np.where(np.isfinite(train), train, med)
    t = np.where(np.isfinite(test), test, med)
    scaler = StandardScaler().fit(x)
    return scaler.transform(x).clip(-6, 6), scaler.transform(t).clip(-6, 6)


def predict(x, y, test, n_basic, motor=False):
    x, t = transform(x, test)
    y = y.clip(-0.15, 0.15)
    bound, alpha, scale = (0.04, 100, 0.65) if motor else (0.15, 30, 1.0)
    output = {
        "anchor": scale
        * Ridge(alpha=alpha)
        .fit(x[:, :n_basic], y.clip(-bound, bound))
        .predict(t[:, :n_basic])
    }
    models = {
        "ridge": Ridge(alpha=100),
        "forest": RandomForestRegressor(
            n_estimators=48,
            max_depth=4,
            min_samples_leaf=16,
            max_features=0.65,
            random_state=42,
            n_jobs=1,
        ),
        "xgboost": XGBRegressor(
            n_estimators=55,
            max_depth=2,
            learning_rate=0.045,
            min_child_weight=18,
            reg_lambda=10,
            n_jobs=1,
            tree_method="hist",
            random_state=42,
        ),
        "lightgbm": LGBMRegressor(
            n_estimators=55,
            num_leaves=6,
            max_depth=3,
            learning_rate=0.04,
            min_child_samples=25,
            reg_lambda=10,
            random_state=42,
            verbosity=-1,
            n_jobs=1,
            deterministic=True,
            force_col_wise=True,
        ),
    }
    for label, model in models.items():
        model.fit(x, y)
        output[label] = (
            model.booster_.predict(t, num_threads=1)
            if label == "lightgbm"
            else model.predict(t)
        )
    # Convert sign probabilities to expected returns via past conditional magnitudes.
    labels = np.sign(y)
    if len(np.unique(labels)) > 1:
        model = LogisticRegression(alpha=40.0, max_iter=500).fit(x, labels)
        output["logistic"] = model.predict_proba(t) @ np.array(
            [y[labels == k].mean() for k in model.classes_]
        )
    else:
        output["logistic"] = np.full(len(t), y.mean())
    output["ensemble"] = 0.5 * output["anchor"] + 0.5 * np.mean(
        [output[k] for k in CANDIDATES[1:-1]], axis=0
    )
    return {k: np.clip(v, -0.12, 0.12) for k, v in output.items()}


def read_inputs(root=ROOT):
    data = pd.read_csv(root / "reports/study_inputs.csv.gz", dtype={"code": str})
    for k in ("session", "target_session"):
        data[k] = pd.to_datetime(data[k])
    for k in [
        "features_available",
        "available_utc",
        "target_open",
        "cutoff",
        "label_time",
        "inputs_received",
    ]:
        data[k] = pd.to_datetime(data[k], utc=True, format="mixed")
    if (
        data[["available_utc", "features_available", "target_open", "cutoff"]]
        .isna()
        .any()
        .any()
        or (data.features_available < data.available_utc).any()
    ):
        raise ValueError("Invalid timing information")
    if (
        data.actual_return.notna()
        & (data.label_time.isna() | data.label_time.le(data.target_open))
    ).any():
        raise ValueError("A realized outcome needs a later closing bar")
    if (data.features_available > data.cutoff).any() or (
        data.cutoff >= data.target_open
    ).any():
        raise ValueError("Information arrived too late")
    if data.duplicated(["code", "target_session"]).any():
        raise ValueError("Duplicated targets")
    return data


def walk(stock):
    stock = stock.sort_values("target_session").reset_index(drop=True)
    motor = stock.code.iat[0] == SELECTED
    cols = BASE + (ADR if stock.exchange.iat[0] == "HKEX" else [])
    x = stock[cols + TECH + EXTERNAL].to_numpy(float)
    y = stock.actual_return.to_numpy(float)
    usable = stock.active & np.isfinite(y)
    evaluate = stock.target_session.ge(TEST_START) & stock.close.notna()
    work = stock[evaluate].copy()
    work[CANDIDATES] = 0.0
    work["last_fit_label"] = pd.Series(
        pd.NaT, index=work.index, dtype="datetime64[ns, UTC]"
    )
    work["fit_rows"] = 0
    for _, group in work.groupby(work.target_session.dt.to_period("M")):
        cutoff = group.cutoff.min()
        train = (
            usable
            & stock.label_time.le(cutoff)
            & stock.label_time.gt(cutoff - pd.DateOffset(years=2))
        )
        active = group.index[group.active]
        if train.sum() < 90 or not len(active):
            continue
        if stock.loc[train, "target_session"].max() >= group.target_session.min():
            raise ValueError("Future training label")
        pred = predict(x[train], y[train], x[active], len(cols), motor)
        for k, v in pred.items():
            work.loc[active, k] = v
        work.loc[active, "last_fit_label"] = stock.loc[train, "label_time"].max()
        work.loc[active, "fit_rows"] = int(train.sum())
    work["period"] = np.select(
        [
            work.target_session.lt("2025-01-01"),
            work.target_session.lt("2025-07-01"),
            work.target_session.lt("2026-01-01"),
            work.target_session.le(TEST_END),
        ],
        FOLDS,
        default="forward",
    )
    return work


def stats(frame, model):
    actual = frame.actual_return.to_numpy()
    pred = frame[model].to_numpy()
    if not (np.isfinite(actual).all() and np.isfinite(pred).all()):
        raise ValueError("All variants must score exactly the same rows")
    err = (pred - actual) * 1e4
    hit = np.sign(actual) == np.sign(pred)
    return {
        "model": model,
        "n": len(frame),
        "correct": int(hit.sum()),
        "direction_pct": 100 * hit.mean(),
        "mae_bps": np.abs(err).mean(),
        "rmse_bps": np.sqrt(np.mean(err**2)),
    }


def choose(frame):
    # Fixed adoption rule. H1/H2 2025 and the 2026 replay never inform this choice.
    selection = frame[frame.period.eq(FOLDS[0])]
    if len(selection) < 120:
        return "anchor"
    ref = stats(selection, "anchor")
    options = [stats(selection, k) for k in CANDIDATES[1:]]
    eligible = [
        r
        for r in options
        if r["mae_bps"] <= 0.99 * ref["mae_bps"] and r["correct"] >= ref["correct"]
    ]
    return (
        min(eligible, key=lambda r: (r["mae_bps"], -r["correct"], r["model"]))["model"]
        if eligible
        else "anchor"
    )


def summarize(rows):
    output = []
    for period, part in rows.groupby("period"):
        for code, data in [("All", part), *part.groupby("code")]:
            for k in ["unchanged", *CANDIDATES, "selected"]:
                output.append(
                    {
                        "period": period,
                        "code": code,
                        "selected_rule": data.choice.iat[0]
                        if code != "All"
                        else "per stock",
                        "start": data.target_session.min(),
                        "end": data.target_session.max(),
                        **stats(data, k),
                    }
                )
    return pd.DataFrame(output)


def diagnostics(data, root=ROOT):
    reports = root / "reports"
    old = pd.read_csv(
        reports / "study_reference.csv.gz",
        dtype={"code": str},
        parse_dates=["session", "target_session"],
    )
    cols = [
        "code",
        "target_session",
        "session",
        "volatility_20",
        "volume_z",
        "target_index_move",
        "eps_window",
        "active",
        "selected",
    ]
    g = old.merge(
        data[cols],
        on=["code", "session", "target_session"],
        validate="one_to_one",
        how="left",
    )
    if g.selected.isna().any():
        raise ValueError("Study missing an original target")
    g["absolute_error_bps"] = 1e4 * (g.preopen_return - g.actual_return).abs()
    g["direction_hit"] = np.sign(g.preopen_return).eq(np.sign(g.actual_return))
    g["high_volatility"] = g.volatility_20.ge(0.03)
    g["volume_spike"] = g.volume_z.ge(2)
    g["market_shock"] = g.target_index_move.abs().ge(0.02)
    g["large_stock_move"] = g.actual_return.abs().ge(0.04)
    g["us_holiday_or_missing"] = ~g.active
    report = []
    for code, part in [("All", g), *g.groupby("code")]:
        segments = {"all": part, "latest 60": part[part.period.eq("test")]}
        for flag in [
            "high_volatility",
            "volume_spike",
            "market_shock",
            "large_stock_move",
            "eps_window",
            "us_holiday_or_missing",
        ]:
            segments[flag] = part[part[flag]]
            segments["outside_" + flag] = part[~part[flag]]
        for segment, frame in segments.items():
            if not len(frame):
                continue
            report.append(
                {
                    "code": code,
                    "segment": segment,
                    "wrong": int((~frame.direction_hit).sum()),
                    "flat_actual": frame.actual_return.eq(0).sum(),
                    "predicted_up_wrong": int(
                        (frame.preopen_return.gt(0) & ~frame.direction_hit).sum()
                    ),
                    "predicted_down_wrong": int(
                        (frame.preopen_return.lt(0) & ~frame.direction_hit).sum()
                    ),
                    **stats(frame, "preopen_return"),
                }
            )
    pd.DataFrame(report).to_csv(reports / "failure_analysis.csv", index=False)
    errors = (
        g.sort_values("absolute_error_bps", ascending=False).groupby("code").head(5)
    )
    errors[
        [
            "exchange",
            "code",
            "target_session",
            "preopen_return",
            "actual_return",
            "direction_hit",
            "absolute_error_bps",
            "high_volatility",
            "volume_spike",
            "market_shock",
            "large_stock_move",
            "eps_window",
        ]
    ].to_csv(reports / "largest_errors.csv", index=False)
    comparisons = []
    for label, part in [("2026 common", g), ("latest 60", g[g.period.eq("test")])]:
        for code, part2 in [("All", part), *part.groupby("code")]:
            for k in ["preopen_return", "selected"]:
                comparisons.append({"window": label, "code": code, **stats(part2, k)})
    pd.DataFrame(comparisons).to_csv(reports / "common_dates.csv", index=False)


def freeze(rows, root):
    # Only local runs with dated source manifests may issue a new experiment.
    issued = datetime.now(UTC)
    path = root / "reports/shadow"
    path.mkdir(exist_ok=True)
    for market, part in rows.groupby("exchange"):
        latest = part[part.target_session == part.target_session.max()]
        if (
            len(latest) != 5
            or latest.actual_close.notna().any()
            or not latest.fit_rows.gt(0).all()
        ):
            continue
        if (
            not latest.inputs_received.le(issued).all()
            or not latest.features_available.le(issued).all()
            or not latest.cutoff.gt(issued).all()
        ):
            continue
        records = [
            {
                "code": r.code,
                "exchange": market,
                "reference_close": r.close,
                "target_session": str(r.target_session.date()),
                "issued_utc": issued.isoformat(),
                "cutoff_utc": r.cutoff.isoformat(),
                "model": r.choice,
                "forecast_close": r.close * (1 + r.selected),
                "alternatives": {k: r.close * (1 + getattr(r, k)) for k in CANDIDATES},
            }
            for r in latest.itertuples()
        ]
        archive(path / f"{market}_{records[0]['target_session']}.json", records)


def run(root=ROOT, issue=False):
    reports = root / "reports"
    frames = []
    with threadpool_limits(limits=1):
        for code, stock in read_inputs(root).groupby("code"):
            g = walk(stock)
            settled = g[g.actual_return.notna() & g.period.ne("forward")]
            choice = choose(settled)
            g["selected"] = g[choice]
            g["choice"] = choice
            g["unchanged"] = 0.0
            frames.append(g)
            print(code, choice, flush=True)
    rows = pd.concat(frames, ignore_index=True)
    settled = rows[rows.actual_return.notna() & rows.period.ne("forward")].copy()
    keep = [
        "exchange",
        "code",
        "period",
        "session",
        "target_session",
        "cutoff",
        "last_fit_label",
        "fit_rows",
        "close",
        "actual_return",
        "choice",
        *CANDIDATES,
        "selected",
    ]
    settled[keep].to_csv(
        reports / "benchmark_predictions.csv.gz",
        compression={"method": "gzip", "mtime": 0},
        index=False,
    )
    metrics = summarize(settled)
    metrics.to_csv(reports / "model_benchmark.csv", index=False)
    diagnostics(settled, root)
    if issue:
        freeze(rows, root)
    print(
        metrics[
            metrics.code.eq("All") & metrics.model.isin(["anchor", "selected"])
        ].to_string(index=False, float_format="%.2f")
    )


if __name__ == "__main__":
    run()
