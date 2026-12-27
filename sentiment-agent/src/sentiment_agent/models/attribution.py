"""Keep hindsight publication reconstructions and prospectively issued comparisons separate."""

import json
from datetime import UTC, datetime

import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge

from ..config import ROOT, WINDOW_DAYS
from .automakers import SELECTED
from .forecast import archive
from .research import SENSITIVITY, sample, summarize_text

KEY = ["exchange", "code", "target_session"]
VARIANTS = ["market", "social", "news", "combined", "text_only"]
TRIAL = VARIANTS + ["weighted"]


def variants(market, vol, social, news):
    effect = SENSITIVITY * vol
    average = (social + news) / 2
    return {
        "market": market,
        "social": market + effect * social,
        "news": market + effect * news,
        "combined": market + effect * average,
        "text_only": effect * average,
    }


def features_at(items, when, extra_hours=0):
    ok = (items.published_utc > when - pd.Timedelta(days=WINDOW_DAYS)) & (
        items.assumed_utc + pd.Timedelta(hours=extra_hours) <= when
    )
    selected = items[ok]
    social = selected[selected.kind == "social"]
    news = selected[selected.kind == "news"]
    means = social.groupby("source").score.mean()
    return {
        "sources": len(means),
        "mentions": len(social),
        "articles": len(news),
        "social_tone": means.mean(),
        "news_tone": news.score.mean(),
        "last_assumed_utc": selected.assumed_utc.max()
        + pd.Timedelta(hours=extra_hours),
    }


def event_table(root):
    items = pd.read_csv(root / "reports/reconstructed_scores.csv", dtype={"code": str})
    for c in ["observed_utc", "published_utc", "assumed_utc"]:
        items[c] = pd.to_datetime(items[c], utc=True, format="mixed")
    if (items.assumed_utc < items.published_utc).any() or not items.score.between(
        -1, 1
    ).all():
        raise ValueError("Invalid text timing or score")
    return items


def market_table(root):
    def read(name):
        return pd.read_csv(root / "reports" / name, dtype={"code": str})

    base = read("study_reference.csv.gz").query("period == 'test'").copy()
    checks = read("study_inputs.csv.gz")
    data = base.merge(
        checks[["code", "target_session", "volatility_20", "label_time"]],
        on=["code", "target_session"],
        validate="one_to_one",
        how="left",
    )
    for field in ("label_time", "cutoff_utc"):
        data[field] = pd.to_datetime(data[field], utc=True, format="mixed")
    if data[["volatility_20", "preopen_return", "label_time"]].isna().any().any():
        raise ValueError("Missing baseline for the frozen study")
    return data


def reconstruct(data, items):
    groups = {c: g for c, g in items.groupby("code")}
    output = []
    for r in data.itertuples():
        events = groups.get(r.code, items.iloc[:0])
        for delay in (0, 24):
            scores = features_at(events, r.cutoff_utc, delay)
            if not scores["sources"] or not scores["articles"]:
                continue
            output.append(
                {
                    "exchange": r.exchange,
                    "code": r.code,
                    "target_session": r.target_session,
                    "cutoff_utc": r.cutoff_utc,
                    "extra_hours": delay,
                    "label_time": r.label_time,
                    "fresh_us": r.train_rows > 0,
                    "actual_return": r.actual_return,
                    "volatility_20": r.volatility_20,
                    **scores,
                    **variants(
                        r.preopen_return,
                        r.volatility_20,
                        scores["social_tone"],
                        scores["news_tone"],
                    ),
                }
            )
    return (
        pd.DataFrame(output)
        .sort_values(["target_session", "code", "extra_hours"])
        .reset_index(drop=True)
    )


def fit_residuals(frame):
    # Fit only past, settled residuals. A zero signal leaves the baseline unchanged.
    rows = frame.sort_values("cutoff_utc").copy()
    rows["learned"] = np.nan
    rows["fit_rows"] = 0
    rows["last_train_utc"] = pd.Series(
        pd.NaT, index=rows.index, dtype="datetime64[ns, UTC]"
    )
    cols = ["social_tone", "news_tone"]
    for t, g in rows.groupby("cutoff_utc"):
        past = rows.loc[
            (rows.label_time <= t)
            & (rows.target_session < g.target_session.min())
            & rows.volatility_20.gt(0)
        ]
        if len(past) < 90 or past.target_session.nunique() < 20:
            continue
        residual = ((past.actual_return - past.market) / past.volatility_20).clip(-3, 3)
        reg = Ridge(alpha=10, fit_intercept=False).fit(past[cols], residual)
        rows.loc[g.index, "learned"] = g.market + g.volatility_20 * reg.predict(
            g[cols]
        ).clip(-0.5, 0.5)
        rows.loc[g.index, "fit_rows"] = len(past)
        rows.loc[g.index, "last_train_utc"] = past.label_time.max()
    return rows


def paired(frame, models, label):
    results = []
    if frame.empty:
        return results
    data = frame.copy()
    if (
        data[["actual_return", *models]].isna().any().any()
        or data.duplicated(KEY).any()
    ):
        raise ValueError("Comparison needs unique, common and complete outcomes")
    for model in models:
        pred = data[model]
        y = data.actual_return
        delta = (pred - y) * 1e4
        hit = np.sign(pred).eq(np.sign(y))
        ref_hit = np.sign(data.market).eq(np.sign(y))
        baseline = (data.market - y).abs() * 1e4
        daily = (
            pd.DataFrame(
                {
                    "date": data.target_session,
                    "n": 1,
                    "hits": hit.astype(int) - ref_hit.astype(int),
                    "gain": baseline - delta.abs(),
                }
            )
            .groupby("date")
            .sum()
        )
        row = {
            "sample": label,
            "model": model,
            "n": len(data),
            "dates": len(daily),
            "stocks": data.code.nunique(),
            "first": daily.index.min(),
            "last": daily.index.max(),
            "hits": int(hit.sum()),
            "direction_pct": 100 * hit.mean(),
            "mae_bps": delta.abs().mean(),
            "rmse_bps": np.sqrt(np.mean(delta**2)),
            "gain_bps": baseline.mean() - delta.abs().mean(),
            "direction_gain_pp": 100 * (hit.mean() - ref_hit.mean()),
        }
        if len(daily) >= 20:
            n = len(daily)
            starts = np.random.default_rng(42).integers(n, size=(2000, (n + 4) // 5, 1))
            idx = ((starts + np.arange(5)) % n).reshape(2000, -1)[:, :n]
            count, hits, gain = (
                daily[["n", "hits", "gain"]].to_numpy()[idx].sum(axis=1).T
            )
            for key, values in [
                ("direction_gain_pp", 100 * hits / count),
                ("gain_bps", gain / count),
            ]:
                row[key + "_low"], row[key + "_high"] = np.quantile(
                    values, [0.025, 0.975]
                )
        results.append(row)
    return results


def placebo(frame):
    # Rotate an entire stock's tone sequence together. A diagnostic, never a feature.
    rng = np.random.default_rng(197)
    base = frame.reset_index(drop=True)
    tone = ((base.social_tone + base.news_tone) / 2).to_numpy()
    actual = base.actual_return.to_numpy()
    pred = base.market.to_numpy()
    scale = SENSITIVITY * base.volatility_20.to_numpy()
    errors = np.zeros(1000)
    rolled = np.empty_like(tone)
    groups = list(base.groupby("code").indices.values())
    for i in range(len(errors)):
        for g in groups:
            rolled[g] = np.roll(tone[g], rng.integers(1, len(g)) if len(g) > 1 else 0)
        errors[i] = np.abs(pred + scale * rolled - actual).mean() * 1e4
    real = np.abs(base.combined - actual).mean() * 1e4
    return {
        "n": len(base),
        "real_mae_bps": real,
        "rotations": len(errors),
        "rotated_median_bps": np.median(errors),
        "rotated_as_good_fraction": (errors <= real).mean(),
    }


def replay(root=ROOT):
    folder = root / "reports"
    data = market_table(root)
    frame = reconstruct(data, event_table(root))
    normal = frame.loc[frame.extra_hours.eq(0)]
    normal = fit_residuals(normal)
    two = normal[normal.sources.ge(2)]
    slower = frame[frame.extra_hours.eq(24)]
    identical = normal.merge(slower[KEY], on=KEY, validate="one_to_one")
    later = slower.merge(identical[KEY], on=KEY, validate="one_to_one")
    results = paired(normal, VARIANTS, "one_or_more")
    results += paired(normal[normal.fresh_us], VARIANTS, "fresh_us")
    results += paired(two, VARIANTS, "two_or_more")
    results += paired(identical, VARIANTS, "matched_normal")
    results += paired(later, VARIANTS, "matched_plus_24h")
    results += paired(
        normal.dropna(subset=["learned"]),
        ["market", "combined", "learned"],
        "rolling_fit",
    )
    by_stock = []
    for (exchange, code), part in normal.groupby(["exchange", "code"]):
        for row in paired(part, VARIANTS, "one_or_more"):
            by_stock.append({"exchange": exchange, "code": code, **row})
    pd.DataFrame(by_stock).to_csv(folder / "sentiment_by_stock.csv", index=False)
    metrics = pd.DataFrame(results)
    metrics.to_csv(folder / "sentiment_comparison.csv", index=False)
    pd.concat([normal, slower], ignore_index=True).to_csv(
        folder / "sentiment_trials.csv", index=False
    )
    pd.DataFrame([placebo(normal)]).to_csv(
        folder / "sentiment_placebo.csv", index=False
    )
    print(
        metrics[metrics.model.isin(["market", "combined", "learned"])][
            [
                "sample",
                "model",
                "n",
                "dates",
                "direction_pct",
                "mae_bps",
                "gain_bps",
                "gain_bps_low",
                "gain_bps_high",
            ]
        ]
        .round(3)
        .to_string(index=False)
    )
    return metrics


def record_trial(row, items, issued):
    text_time = pd.Timestamp(row["text_cutoff_utc"])
    deadline = pd.Timestamp(row["target_open_utc"]) - pd.Timedelta(minutes=30)
    if not text_time <= pd.Timestamp(row["issued_utc"]) <= issued < deadline:
        return None
    window = sample(items, text_time)
    window = window[(window.exchange == row["exchange"]) & (window.code == row["code"])]
    stats = summarize_text(window, row["exchange"])
    if stats["sources"] < 2 or not stats["articles"] or row["adjusted_return"] is None:
        return None
    for key in ("sources", "articles", "mentions", "social_tone", "news_tone"):
        if not np.isclose(stats[key], row[key], atol=1e-10, rtol=0):
            return None
    social = window[window.kind.eq("social")]
    tone = np.mean(
        [np.average(g.score, weights=g.weight) for _, g in social.groupby("source")]
    )
    vol = row["volatility_20"]
    values = variants(
        row["preopen_return"], vol, stats["social_tone"], stats["news_tone"]
    )
    if not np.isclose(values["combined"], row["adjusted_return"], rtol=0, atol=1e-12):
        raise ValueError("Issued adjustment does not match the experimental rule")
    values["weighted"] = (
        values["market"] + SENSITIVITY * vol * (tone + stats["news_tone"]) / 2
    )
    return {
        **{
            k: row[k]
            for k in [
                *KEY,
                "reference_close",
                "target_open_utc",
                "text_cutoff_utc",
                "method",
            ]
        },
        "original_issue": row["issued_utc"],
        "registered": issued.isoformat(),
        **stats,
        **values,
    }


def register(root=ROOT):
    folder = root / "reports"
    dest = folder / "trials"
    dest.mkdir(exist_ok=True)
    observed = pd.read_parquet(root / "data/processed/sentiment/items.parquet")
    records = {}
    for name in ["preopen", "automakers"]:
        for path in (folder / name).glob("*.json"):
            for row in json.loads(path.read_text(encoding="utf8")):
                if name == "automakers" and row["code"] != SELECTED:
                    continue
                records[tuple(row[k] for k in KEY)] = row
    for key, row in records.items():
        path = dest / ("_".join(key) + ".json")
        if path.exists():
            continue
        issued = datetime.now(UTC)
        result = record_trial(row, observed, issued)
        if result:
            archive(path, [result])
    return track(root)


def track_shadow(reports, prices):
    rows = []
    for path in sorted((reports / "shadow").glob("*.json")):
        for r in json.loads(path.read_text(encoding="utf8")):
            if not pd.Timestamp(r["issued_utc"]) < pd.Timestamp(r["cutoff_utc"]):
                raise ValueError("Late shadow forecast")
            if not np.isclose(
                r["forecast_close"], r["alternatives"][r["model"]], rtol=0, atol=1e-8
            ):
                raise ValueError("Selected forecast differs from the registered model")
            key = tuple(r[k] for k in KEY)
            record = {k: v for k, v in r.items() if k != "alternatives"}
            record.update(
                status="pending", actual_close=np.nan, absolute_error_bps=np.nan
            )
            if key in prices.index:
                bar = prices.loc[key]
                if bar.stock_splits:
                    record.update(status="split excluded")
                else:
                    record.update(
                        status="observed",
                        actual_close=bar.close,
                        absolute_error_bps=1e4
                        * abs(bar.close - r["forecast_close"])
                        / r["reference_close"],
                    )
            rows.append(
                {**record, **{k + "_close": v for k, v in r["alternatives"].items()}}
            )
    if rows:
        pd.DataFrame(rows).to_csv(reports / "shadow_tracking.csv", index=False)


def track(root=ROOT):
    reports = root / "reports"
    prices = pd.read_csv(reports / "daily_prices.csv", dtype={"code": str}).set_index(
        ["exchange", "code", "session"]
    )
    if not prices.index.is_unique:
        raise ValueError("Duplicate price bars")
    available = pd.to_datetime(
        prices.close_utc, utc=True, format="mixed"
    ) + pd.Timedelta(minutes=15)
    prices = prices[
        available.le(datetime.now(UTC)) & prices.close.gt(0) & np.isfinite(prices.close)
    ]
    track_shadow(reports, prices)
    rows = []
    for path in sorted((reports / "trials").glob("*.json")):
        for r in json.loads(path.read_text(encoding="utf8")):
            if not (
                pd.Timestamp(r["latest_observation"])
                <= pd.Timestamp(r["text_cutoff_utc"])
                <= pd.Timestamp(r["original_issue"])
                <= pd.Timestamp(r["registered"])
                < pd.Timestamp(r["target_open_utc"]) - pd.Timedelta(minutes=30)
            ):
                raise ValueError("Invalid prospective trial timestamps")
            key = tuple(r[k] for k in KEY)
            r.update(status="pending", actual_return=np.nan, actual_close=np.nan)
            for k in TRIAL:
                r[k + "_close"] = r["reference_close"] * (1 + r[k])
            if key in prices.index:
                bar = prices.loc[key]
                if bar.stock_splits:
                    r.update(status="split excluded")
                else:
                    r.update(
                        status="observed",
                        actual_return=bar.close / r["reference_close"] - 1,
                        actual_close=bar.close,
                    )
            rows.append(r)
    frame = pd.DataFrame(rows)
    if not len(frame):
        return frame
    if frame.duplicated(KEY).any():
        raise ValueError("Duplicate prospective trials")
    frame.to_csv(reports / "prospective_trials.csv", index=False)
    done = frame.loc[frame.status.eq("observed")]
    summary = paired(done, TRIAL, "observed")
    if not summary:
        summary = [
            {
                "sample": "pending",
                "model": k,
                "n": 0,
                "dates": 0,
                "direction_pct": None,
                "mae_bps": None,
                "gain_bps": None,
            }
            for k in TRIAL
        ]
    pd.DataFrame(summary).to_csv(reports / "prospective_metrics.csv", index=False)
    print("Registered", len(frame), "prospective cases. Settled", len(done))
    return frame


if __name__ == "__main__":
    replay()
    register()
