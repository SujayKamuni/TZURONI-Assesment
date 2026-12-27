"""Fixed-rule pre-open challenger. Compare on identical dates and keep first issues."""

import json
from datetime import UTC, datetime

import numpy as np
import pandas as pd

from ..config import ROOT
from ..features.overnight import domestic, features, history, motor_features, us_panel
from ..prepare.dataset import KEY
from .comparison import pooled_metrics
from .forecast import archive
from .research import SENSITIVITY, estimate, sample, summarize_text

MIN_OBS = 90
ALPHA = 30.0


def walk(stock, us, dates, *, motor=False):
    data, basic, extra = features(stock, us)
    designs = (
        [(basic + extra, "ADR + funds"), (basic, "funds")]
        if extra
        else [(basic, "funds")]
    )
    if motor:
        if data.code.iloc[0] not in ("000270", "005380"):
            raise ValueError("Automaker model limited to Kia and Hyundai")
        designs.insert(0, (motor_features(data, basic), "auto peers"))
    y = data.actual_return.to_numpy(dtype=float)
    arrays = [(data[cols].to_numpy(float), name) for cols, name in designs]
    active = data.active.to_numpy()
    times = pd.DatetimeIndex(data.label_time)
    rows = []
    for i in data.index[data.target_session.isin(dates)]:
        r = data.iloc[i]
        if pd.isna(r.close):
            continue
        # Defaults are explicit and remain in the all-session comparison.
        pred = 0.0
        method = "no fresh US session" if not active[i] else "short history"
        n = 0
        last_label = None
        known = (times <= r.cutoff) & (data.index < i) & active & np.isfinite(y)
        if active[i]:
            for x, name in arrays:
                fit = known & np.isfinite(x).all(axis=1)
                if fit.sum() < MIN_OBS or not np.isfinite(x[i]).all():
                    continue
                # Standardization is estimated anew inside each expanding window.
                train = x[fit]
                avg = train.mean(axis=0)
                scale = train.std(axis=0)
                scale[scale < 1e-9] = 1.0
                z = (train - avg) / scale
                # Chosen using 2024 development dates. Restrict the influence of extreme returns.
                bound, penalty, shrink = (
                    (0.04, 100.0, 0.65) if name == "auto peers" else (0.15, ALPHA, 1.0)
                )
                response = y[fit].clip(-bound, bound)
                coef = np.linalg.solve(
                    z.T @ z + penalty * np.eye(z.shape[1]),
                    z.T @ (response - response.mean()),
                )
                pred = float(
                    np.clip(
                        shrink * (response.mean() + (x[i] - avg) / scale @ coef),
                        -0.12,
                        0.12,
                    )
                )
                method = name
                n = len(train)
                last_label = times[fit].max()
                break
        rows.append(
            {
                "exchange": r.exchange,
                "code": r.code,
                "session": r.session,
                "target_session": r.target_session,
                "target_open_utc": r.target_open,
                "cutoff_utc": r.cutoff,
                "us_available_utc": r.us_available,
                "last_label_utc": last_label,
                "method": method,
                "train_rows": n,
                "reference_close": r.close,
                "preopen_return": pred,
                "preopen_close": r.close * (1 + pred),
                "actual_close": r.actual_close,
                "actual_return": r.actual_return,
            }
        )
    return pd.DataFrame(rows)


def summarize(df):
    rows = []
    for (period, exchange, code), g in df.groupby(["period", *KEY]):
        row = {
            "period": period,
            "exchange": exchange,
            "code": code,
            "start": g.target_session.min(),
            "end": g.target_session.max(),
            "n": len(g),
            "active": int(g.train_rows.gt(0).sum()),
        }
        for prefix, col in [
            ("preopen", "preopen_close"),
            ("no_change", "reference_close"),
            ("original", "price_close"),
        ]:
            if col not in g or g[col].isna().any():
                continue
            error = (g[col] - g.actual_close).abs()
            row[prefix + "_mae"] = error.mean()
            row[prefix + "_bps"] = (error / g.reference_close).mean() * 1e4
            row[prefix + "_hits"] = int(
                np.sign(g[col] - g.reference_close).eq(np.sign(g.actual_return)).sum()
            )
            row[prefix + "_direction"] = 100 * row[prefix + "_hits"] / len(g)
        rows.append(row)
    return pd.DataFrame(rows)


def compare(panel, earlier, us, original):
    # The earlier period uses only its own pre-2025 history. Do not carry later fitted parameters back.
    old = []
    for _, stock in earlier.groupby(KEY):
        dates = stock.loc[stock.target_session.dt.year == 2024, "target_session"]
        old.append(walk(stock, us, dates))
    previous = (
        pd.concat(old, ignore_index=True)
        .dropna(subset=["actual_return"])
        .assign(period="2024 check")
    )
    rows = []
    for (market, code), stock in panel.groupby(KEY):
        wanted = original.loc[(original.code == code) & (original.exchange == market)]
        wanted = wanted.loc[wanted.price_close.notna() & wanted.actual_return.notna()]
        pred = walk(stock, us, wanted.target_session)
        both = pred.merge(
            wanted[[*KEY, "target_session", "price_close", "fold", "actual_close"]],
            on=[*KEY, "target_session"],
            how="inner",
            validate="one_to_one",
            suffixes=("", "_old"),
        )
        if len(both) != len(wanted) or not np.allclose(
            both.actual_close, both.actual_close_old
        ):
            raise ValueError("Unmatched evaluation targets")
        rows.append(
            both.drop(columns="actual_close_old").rename(columns={"fold": "period"})
        )
    return pd.concat([previous, *rows], ignore_index=True)


def issue(panel, us, items, as_of, folder, received, now=None, *, motor=False):
    now = now or datetime.now(UTC)
    window = sample(items, as_of)
    issued = []
    for exchange, g in panel.groupby("exchange"):
        target = g.target_session.max()
        path = folder / f"{exchange}_{target.date()}.json"
        if path.exists():
            issued.extend(json.loads(path.read_text(encoding="utf8")))
            continue
        if not (as_of <= now < g.cutoff.max() and received <= now):
            continue
        rows = []
        for (_, code), stock in g.groupby(KEY):
            latest = stock.loc[stock.target_session == target].iloc[0]
            p = walk(stock, us, [target], motor=motor).iloc[0]
            if (
                not p.train_rows
                or (motor and p.method != "auto peers")
                or p.us_available_utc > received
                or latest.available_utc > now
                or pd.isna(p.us_available_utc)
                or p.last_label_utc > now
            ):
                continue
            text = summarize_text(
                window[(window.exchange == exchange) & (window.code == code)], exchange
            )
            adjusted = (
                estimate(p.preopen_return, latest.volatility_20, text["tone"])
                if text["sources"] >= 2 and now - as_of <= pd.Timedelta(hours=24)
                else None
            )
            rows.append(
                {
                    "exchange": exchange,
                    "code": code,
                    "session": str(p.session.date()),
                    "target_session": str(target.date()),
                    "target_open_utc": p.target_open_utc.isoformat(),
                    "us_available_utc": p.us_available_utc.isoformat(),
                    "us_received_utc": received.isoformat(),
                    "text_cutoff_utc": as_of.isoformat(),
                    "issued_utc": now.isoformat(),
                    "last_label_utc": p.last_label_utc.isoformat(),
                    "method": p.method,
                    "train_rows": int(p.train_rows),
                    "reference_close": float(p.reference_close),
                    "currency": latest.currency,
                    "sensitivity": SENSITIVITY,
                    "preopen_close": float(p.preopen_close),
                    "preopen_return": float(p.preopen_return),
                    "adjusted_return": adjusted,
                    "adjusted_close": float(p.reference_close) * (1 + adjusted)
                    if adjusted is not None
                    else None,
                    "volatility_20": float(latest.volatility_20),
                    **text,
                }
            )
        if rows:
            issued.extend(archive(path, rows))
    return issued


def track(folder, prices):
    lookup = prices.set_index([*KEY, "session"])
    rows = []
    for p in sorted(folder.glob("*.json")):
        for row in json.loads(p.read_text(encoding="utf8")):
            issued = pd.Timestamp(row["issued_utc"])
            if not (
                pd.Timestamp(row["us_available_utc"])
                <= pd.Timestamp(row["us_received_utc"])
                <= issued
                and pd.Timestamp(row["last_label_utc"])
                <= issued
                < pd.Timestamp(row["target_open_utc"]) - pd.Timedelta(minutes=30)
                and pd.Timestamp(row["text_cutoff_utc"]) <= issued
            ):
                raise ValueError("Inconsistent pre-open forecast timestamps")
            key = (row["exchange"], row["code"], pd.Timestamp(row["target_session"]))
            row.update(status="pending", actual_close=None)
            if key in lookup.index:
                bar = lookup.loc[key]
                row.update(
                    status="split excluded" if bar.stock_splits else "observed",
                    actual_close=bar.close,
                )
                if not bar.stock_splits:
                    ref = row["reference_close"]
                    row["actual_return"] = bar.close / ref - 1
                    for col in ["preopen", "adjusted", "reference"]:
                        value = row[col + "_close"]
                        if value is not None:
                            row[col + "_error"] = abs(value - bar.close)
                            row[col + "_error_bps"] = 1e4 * row[col + "_error"] / ref
                            row[col + "_direction_hit"] = bool(
                                np.sign(value - ref) == np.sign(bar.close - ref)
                            )
            rows.append(row)
    return pd.DataFrame(rows)


def run(root=ROOT, as_of=None):
    reports = root / "reports"
    folder = root / "data/raw/overnight"
    stamp = max(folder.glob("????-??-??/complete.txt"))
    received = datetime.fromisoformat(stamp.read_text(encoding="utf8"))
    us = us_panel(stamp.parent, received)
    data = root / "data/processed"
    prices = pd.read_parquet(data / "features/sessions.parquet")
    panel = domestic(prices, True)
    original = pd.read_csv(
        reports / "walk_forward.csv",
        dtype={"code": str},
        parse_dates=["target_session"],
    )
    results = compare(panel, domestic(history(root), False), us, original)
    metrics = summarize(results)
    results.to_csv(reports / "preopen_predictions.csv", index=False)
    metrics.to_csv(reports / "preopen_metrics.csv", index=False)
    pooled_metrics(results).to_csv(reports / "preopen_summary.csv", index=False)
    for period, g in metrics.groupby("period"):
        print(
            period,
            int(g.n.sum()),
            "active",
            int(g.active.sum()),
            "direction",
            round(g.preopen_hits.sum() * 100 / g.n.sum(), 2),
            "MAE bps",
            round(np.average(g.preopen_bps, weights=g.n), 2),
            "no change",
            round(np.average(g.no_change_bps, weights=g.n), 2),
        )
    if as_of is not None:
        dest = reports / "preopen"
        dest.mkdir(exist_ok=True)
        items = pd.read_parquet(data / "sentiment/items.parquet")
        issued = issue(panel, us, items, as_of, dest, received)
        tracking = track(dest, prices)
        tracking.to_csv(reports / "preopen_tracking.csv", index=False)
        print(len(issued), "pre-open predictions on file")
        return issued


if __name__ == "__main__":
    run()
