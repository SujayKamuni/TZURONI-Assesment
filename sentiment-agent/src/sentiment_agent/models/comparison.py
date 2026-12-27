"""Pool returns, keeping all stock observations for the same date together."""

import numpy as np
import pandas as pd


def pooled_metrics(results, repeats=2000, seed=42):
    """Five-date circular block bootstrap. Bands describe replay variability only."""
    rows = []
    for period, frame in results.groupby("period"):
        for market in ("Both", *sorted(frame.exchange.unique())):
            g = frame if market == "Both" else frame.loc[frame.exchange == market]
            ref = g.reference_close
            actual = np.sign(g.actual_close - ref)
            hit = np.sign(g.preopen_close - ref).eq(actual)
            err = (g.preopen_close - g.actual_close).abs() / ref * 1e4
            flat = (ref - g.actual_close).abs() / ref * 1e4
            by_day = (
                pd.DataFrame(
                    {
                        "date": g.target_session,
                        "n": 1,
                        "hits": hit.astype(int),
                        "gain": flat - err,
                    }
                )
                .groupby("date", sort=True)
                .sum()
            )
            n = len(by_day)
            row = {
                "period": period,
                "exchange": market,
                "first_target": by_day.index.min(),
                "last_target": by_day.index.max(),
                "dates": n,
                "predictions": len(g),
                "active": int(g.train_rows.gt(0).sum()),
                "preopen_hits": int(hit.sum()),
                "preopen_direction_pct": hit.mean() * 100,
                "up_fraction_pct": actual.eq(1).mean() * 100,
                "down_fraction_pct": actual.eq(-1).mean() * 100,
                "preopen_mae_bps": err.mean(),
                "no_change_mae_bps": flat.mean(),
                "gain_bps": (flat - err).mean(),
            }
            if "price_close" in g and g.price_close.notna().all():
                row["original_direction_pct"] = (
                    np.sign(g.price_close - ref).eq(actual).mean() * 100
                )
                row["original_mae_bps"] = (
                    (g.price_close - g.actual_close).abs() / ref
                ).mean() * 1e4
            if n >= 20:
                rng = np.random.default_rng(seed)
                starts = rng.integers(0, n, size=(repeats, (n + 4) // 5, 1))
                idx = ((starts + np.arange(5)) % n).reshape(repeats, -1)[:, :n]
                size, hits, gain = (
                    by_day[["n", "hits", "gain"]].to_numpy()[idx].sum(axis=1).T
                )
                for metric, draws in [
                    ("direction_pct", hits * 100 / size),
                    ("gain_bps", gain / size),
                ]:
                    row[metric + "_low"], row[metric + "_high"] = np.quantile(
                        draws, [0.025, 0.975]
                    )
            rows.append(row)
    return pd.DataFrame(rows)
