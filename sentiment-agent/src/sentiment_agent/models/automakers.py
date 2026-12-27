"""Compare a locked Kia and Hyundai peer model with the original pre-open model."""

from datetime import datetime

import numpy as np
import pandas as pd

from ..config import ROOT
from ..features.overnight import domestic, history, us_panel
from ..ingest.overnight import MOTOR_PEERS
from .comparison import pooled_metrics
from .preopen import issue, track, walk

AUTOS = ("000270", "005380")
# The 2025 comparison improved both metrics for Kia only. Keep this decision fixed.
SELECTED = "000270"


def inputs(root):
    raw = root / "data/raw"
    base = max((raw / "overnight").glob("????-??-??/complete.txt"))
    motor = max((raw / "sector").glob("????-??-??/complete.txt"))

    def seen(stamp):
        return datetime.fromisoformat(stamp.read_text(encoding="utf8"))

    us = us_panel(base.parent, seen(base))
    other = us_panel(motor.parent, seen(motor), symbols=MOTOR_PEERS)
    merged = us.merge(
        other.drop(columns=["us_close", "us_available"]),
        on="us_session",
        how="left",
        validate="one_to_one",
    )
    return merged, max(seen(base), seen(motor))


def paired(panel, us, periods):
    results = []
    for code, stock in panel[panel.code.isin(AUTOS)].groupby("code"):
        dates = periods[code]
        orig = walk(stock, us, dates)
        new = walk(stock, us, dates, motor=True)
        if not orig.target_session.equals(new.target_session):
            raise ValueError("Mismatched peer forecast dates")
        new["baseline_close"] = orig.preopen_close
        new["baseline_return"] = orig.preopen_return
        new["period"] = new.target_session.map(dates)
        results.append(new.dropna(subset=["actual_return"]))
    return pd.concat(results, ignore_index=True)


def compare(panel, earlier, us, existing):
    # The only model-selection block was calendar year 2024. Other dates are checks.
    first = {}
    second = {}
    for code in AUTOS:
        earlier_targets = earlier.loc[earlier.code.eq(code), "target_session"]
        first[code] = {
            d: ("2024 development" if d.year == 2024 else "2023 earlier check")
            for d in earlier_targets
            if d.year in (2023, 2024)
        }
        targets = panel.loc[panel.code.eq(code), "target_session"]
        second[code] = {
            d: "2025 H2 holdout"
            for d in targets
            if pd.Timestamp("2025-07-01") <= d <= pd.Timestamp("2025-12-31")
        }
        for row in existing[
            existing.code.eq(code) & existing.period.ne("2024 check")
        ].itertuples():
            if row.target_session in second[code]:
                continue
            second[code][row.target_session] = row.period
    rows = pd.concat(
        [paired(earlier, us, first), paired(panel, us, second)], ignore_index=True
    )
    for col in ["baseline", "preopen"]:
        rows[col + "_bps"] = (rows[col + "_return"] - rows.actual_return).abs() * 10000
        rows[col + "_hit"] = np.sign(rows[col + "_return"]).eq(
            np.sign(rows.actual_return)
        )
    rows = rows.rename(
        columns={
            col: col.replace("preopen_", "auto_")
            for col in rows
            if col.startswith("preopen_")
        }
    )
    return rows


def summarize(rows):
    result = []
    for (code, period), g in rows.groupby(["code", "period"]):
        row = {
            "code": code,
            "exchange": "KRX",
            "period": period,
            "start": g.target_session.min(),
            "end": g.target_session.max(),
            "n": len(g),
            "peer_fits": g.method.eq("auto peers").sum(),
            "no_change_bps": g.actual_return.abs().mean() * 1e4,
        }
        for model in ["baseline", "auto"]:
            row[model + "_hits"] = g[model + "_hit"].sum()
            row[model + "_direction_pct"] = g[model + "_hit"].mean() * 100
            row[model + "_mae_bps"] = g[model + "_bps"].mean()
            row[model + "_mae_krw"] = (
                (g[model + "_close"] - g.actual_close).abs().mean()
            )
        # Paired circular blocks of 5 target days preserve local dependence.
        hits = (
            g.auto_hit.astype(float).to_numpy()
            - g.baseline_hit.astype(float).to_numpy()
        )
        gain = (g.baseline_bps - g.auto_bps).to_numpy()
        n = len(g)
        starts = np.random.default_rng(42).integers(n, size=(2000, (n + 4) // 5, 1))
        indices = ((starts + np.arange(5)) % n).reshape(2000, -1)[:, :n]
        for name, values in [("gain_bps", gain), ("direction_gain_pp", 100 * hits)]:
            row[name] = values.mean()
            row[name + "_low"], row[name + "_high"] = np.quantile(
                values[indices].mean(axis=1), [0.025, 0.975]
            )
        result.append(row)
    return pd.DataFrame(result)


def selected_model(original, rows):
    base = original.loc[original.period.ne("2024 check")].copy()
    changes = rows.loc[
        rows.code.eq(SELECTED),
        [
            "code",
            "period",
            "target_session",
            "auto_close",
            "auto_return",
            "baseline_close",
            "method",
        ],
    ]
    result = base.merge(
        changes,
        on=["code", "period", "target_session"],
        how="left",
        validate="one_to_one",
        suffixes=("", "_peer"),
    )
    use = result.code.eq(SELECTED)
    if not np.allclose(
        result.loc[use, "preopen_close"], result.loc[use, "baseline_close"], rtol=1e-10
    ):
        raise ValueError("Unmatched Kia benchmark or target dates")
    result["version"] = "original"
    result.loc[use, "version"] = "Kia peer rule"
    for key in ["close", "return"]:
        result.loc[use, "preopen_" + key] = result.loc[use, "auto_" + key]
    return result


def run(root=ROOT, as_of=None):
    reports = root / "reports"
    data = root / "data/processed"
    us, received = inputs(root)
    prices = pd.read_parquet(data / "features/sessions.parquet")
    panel = domestic(prices, True)
    original = pd.read_csv(
        reports / "preopen_predictions.csv",
        dtype={"code": str},
        parse_dates=["target_session"],
    )
    rows = compare(panel, domestic(history(root), False), us, original)
    metrics = summarize(rows)
    combined = selected_model(original, rows)
    pooled_metrics(combined).to_csv(reports / "selected_summary.csv", index=False)
    rows.to_csv(reports / "automaker_predictions.csv", index=False)
    metrics.to_csv(reports / "automaker_metrics.csv", index=False)
    print(
        metrics[
            [
                "code",
                "period",
                "n",
                "baseline_direction_pct",
                "auto_direction_pct",
                "baseline_mae_bps",
                "auto_mae_bps",
            ]
        ]
        .round(2)
        .to_string(index=False)
    )
    if as_of is not None:
        dest = reports / "automakers"
        dest.mkdir(exist_ok=True)
        items = pd.read_parquet(data / "sentiment/items.parquet")
        records = issue(
            panel[panel.code.isin(AUTOS)], us, items, as_of, dest, received, motor=True
        )
        track(dest, prices).to_csv(reports / "automaker_tracking.csv", index=False)
        return records


if __name__ == "__main__":
    run()
