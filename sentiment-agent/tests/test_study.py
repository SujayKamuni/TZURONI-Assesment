import json
import shutil
from decimal import Decimal

import numpy as np
import pandas as pd
import pytest

from sentiment_agent.config import ROOT
from sentiment_agent.features.study import lagged
from sentiment_agent.ingest import archive_news
from sentiment_agent.ingest.news import NewsStop
from sentiment_agent.models import attribution as text
from sentiment_agent.models import benchmark

REPORTS = ROOT / "reports"
has_snapshot = pytest.mark.skipif(
    not (REPORTS / "study_reference.csv.gz").is_file(), reason="No dated study inputs"
)


def read(name):
    return pd.read_csv(REPORTS / name, dtype={"code": str})


def test_funded_archive_stops_before_auth(tmp_path):
    (tmp_path / "config").mkdir()
    shutil.copy(ROOT / "config/assets.csv", tmp_path / "config/assets.csv")
    assert len(list(archive_news.plan(tmp_path))) == 50
    with pytest.raises(NewsStop, match="free balance"):
        archive_news.fetch(Decimal("0.19"), tmp_path)
    for record in [{}, {"costDollars": {"total": 0.005}}]:
        with pytest.raises(NewsStop):
            archive_news.cost(record)
    folder, _ = next(archive_news.plan(tmp_path))
    folder.mkdir(parents=True)
    with pytest.raises(NewsStop, match="incomplete"):
        archive_news.fetch(Decimal("0.2"), tmp_path)


def test_commodity_availability_lag():
    cutoff = pd.Timestamp("2026-01-02 12:00", tz="UTC")
    x = pd.DataFrame({"cutoff": [cutoff - pd.Timedelta(minutes=1), cutoff]})
    crude = pd.Series([0.02], index=pd.to_datetime(["2026-01-01"]))
    g = lagged(x, crude, "oil")
    assert pd.isna(g.oil[0]) and g.oil[1] == 0.02


def test_study_selection_is_independent_of_later_outcomes():
    x = pd.DataFrame(
        {
            "actual_return": np.full(240, 0.03),
            "period": [benchmark.FOLDS[0]] * 120 + [benchmark.FOLDS[-1]] * 120,
        }
    )
    for m in benchmark.CANDIDATES:
        x[m] = 0.02
    x.loc[:119, "ridge"] = 0.029
    x.loc[120:, "ridge"] = -0.04
    x.loc[120:, "forest"] = 0.03
    assert benchmark.choose(x) == "ridge"
    x.loc[:119, "ridge"] = 0.02001
    assert benchmark.choose(x) == "anchor"


def test_publication_cutoff_has_no_future_items():
    t = pd.Timestamp("2026-10-23 00:00Z")
    events = pd.DataFrame(
        {
            "source": ["a", "a", "b", "c", "d", "e"],
            "kind": ["social"] * 5 + ["news"],
            "score": [0.4, 0.6, -0.1, -0.9, 0.9, -0.3],
            "published_utc": [
                t - pd.Timedelta(hours=x) for x in [2, 3, 4, 240, 0.5, 36]
            ],
            "assumed_utc": [t - pd.Timedelta(hours=x) for x in [1, 2, 3, 239, -0.5, 0]],
        }
    )
    sample = text.features_at(events, t)
    assert sample["sources"] == 2 and sample["mentions"] == 3
    assert sample["social_tone"] == pytest.approx(0.2)
    assert sample["news_tone"] == pytest.approx(-0.3)
    assert text.features_at(events, t, 24)["sources"] == 0


@has_snapshot
def test_training_and_target_chronology():
    x = benchmark.read_inputs()
    assert x.available_utc.le(x.cutoff).all()
    assert x.cutoff.lt(x.target_open).all()
    assert not {
        "target_index_move",
        "actual_return",
        "eps_window",
        "actual_close",
    }.intersection(benchmark.BASE + benchmark.ADR + benchmark.TECH + benchmark.EXTERNAL)
    fitted = read("benchmark_predictions.csv.gz").query("fit_rows>0")
    last = pd.to_datetime(fitted.last_fit_label, utc=True)
    cutoff = pd.to_datetime(fitted.cutoff, utc=True)
    assert last.le(cutoff).all()
    assert fitted.fit_rows.ge(90).all()
    for _, g in fitted.groupby("code"):
        assert g.choice.nunique() == 1
        assert np.allclose(g.selected, g[g.choice.iat[0]])


@has_snapshot
def test_benchmark_recomputes_common_dates():
    reference = read("study_reference.csv.gz")
    grid = read("benchmark_predictions.csv.gz")
    data = reference.merge(
        grid, on=text.KEY, validate="one_to_one", suffixes=("", "_new")
    )
    assert len(data) == len(reference) == 2400
    assert np.allclose(data.actual_return, data.actual_return_new, atol=1e-10, rtol=0)
    assert np.allclose(data.reference_close, data.close)
    for r in read("common_dates.csv").itertuples():
        frame = data if r.code == "All" else data[data.code.eq(r.code)]
        if r.window == "latest 60":
            frame = frame[frame.period.eq("test")]
        stats = benchmark.stats(frame, r.model)
        for k in ["correct", "direction_pct", "mae_bps", "n"]:
            assert stats[k] == pytest.approx(getattr(r, k))


@has_snapshot
def test_text_study_recomputes_paired_metrics():
    frame = read("sentiment_trials.csv")
    all_rows = frame[frame.extra_hours.eq(0)]
    assert not all_rows.duplicated(text.KEY).any()
    assert (
        pd.to_datetime(frame.last_assumed_utc, utc=True, format="mixed")
        .le(pd.to_datetime(frame.cutoff_utc, utc=True))
        .all()
    )
    fitted = all_rows[all_rows.learned.notna()]
    assert fitted.fit_rows.ge(90).all()
    assert (
        pd.to_datetime(fitted.last_train_utc, utc=True)
        .le(pd.to_datetime(fitted.cutoff_utc, utc=True))
        .all()
    )
    assert np.allclose(frame.combined, (frame.social + frame.news) / 2)
    assert np.allclose(frame.combined, frame.market + frame.text_only)
    expected = read("sentiment_comparison.csv")
    for name, sample in [
        ("one_or_more", all_rows),
        ("two_or_more", all_rows[all_rows.sources >= 2]),
        ("fresh_us", all_rows[all_rows.fresh_us]),
    ]:
        by_model = expected[expected["sample"] == name].set_index("model")
        for r in text.paired(sample, text.VARIANTS, name):
            for k in ["direction_pct", "mae_bps", "gain_bps", "n", "dates", "hits"]:
                assert r[k] == pytest.approx(by_model.loc[r["model"], k])
    with pytest.raises(ValueError, match="unique"):
        text.paired(pd.concat([all_rows, all_rows]), text.VARIANTS, "invalid")


@has_snapshot
def test_forward_results_guarded(tmp_path):
    folder = tmp_path / "reports"
    for kind in ["trials", "shadow"]:
        shutil.copytree(REPORTS / kind, folder / kind)
    p = folder / "trials/KRX_000270_2026-12-28.json"
    original = p.read_bytes()
    row = json.loads(original)[0]
    bar = {
        "exchange": "KRX",
        "code": "000270",
        "session": "2026-12-28",
        "stock_splits": 0,
        "close": 112000,
        "close_utc": "2099-01-01T00:00:00Z",
    }

    def check(status):
        pd.DataFrame([bar]).to_csv(folder / "daily_prices.csv", index=False)
        result = text.track(tmp_path)
        shadow = pd.read_csv(folder / "shadow_tracking.csv", dtype={"code": str})
        for group in [result, shadow]:
            found = group.loc[
                (group.code == "000270") & (group.target_session == bar["session"])
            ].iloc[0]
            assert found.status == status
            if status == "observed":
                assert found.actual_close == bar["close"]
            else:
                assert pd.isna(found.actual_close)
        assert p.read_bytes() == original

    check("pending")
    bar.update(close_utc="2026-12-28T06:30:00Z", stock_splits=1)
    from unittest.mock import patch

    with patch.object(text, "datetime") as clock:
        clock.now.return_value = pd.Timestamp("2026-12-28T06:45:00Z")
        check("split excluded")
        bar.update(stock_splits=0)
        check("observed")
    row["registered"] = row["target_open_utc"]
    p.write_text(json.dumps([row]), encoding="utf8")
    with pytest.raises(ValueError, match="timestamps"):
        text.track(tmp_path)


@has_snapshot
def test_issued_prices_agree_with_standalone_data():
    table = read("market_overview.csv")
    cases = read("prospective_trials.csv")
    joined = table.merge(cases, on=text.KEY, validate="one_to_one")
    assert joined.sources_y.ge(2).all() and joined.articles_y.ge(1).all()
    assert np.allclose(joined.forecast_close, joined.combined_close)
    if table.target_session.eq("2026-12-28").all():
        assert len(joined) == 10
        assert (
            round(joined.loc[joined.code == "000270", "combined_close"].item())
            == 111599
        )
