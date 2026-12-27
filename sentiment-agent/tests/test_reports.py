import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from sentiment_agent.config import ROOT, load_assets
from sentiment_agent.prepare.dataset import KEY

REPORTS = ROOT / "reports"
pytestmark = pytest.mark.skipif(
    not (REPORTS / "market_overview.csv").exists(), reason="No saved snapshot"
)


def read(file):
    return pd.read_csv(REPORTS / file, dtype={"code": str})


def test_report_matches_across_outputs():
    table = read("market_overview.csv")
    expected = set(load_assets().set_index(KEY).index)
    assert set(table.set_index(KEY).index) == expected
    assert table.groupby("exchange").size().to_dict() == {"HKEX": 5, "KRX": 5}
    sources = read("source_coverage.csv")
    assert len(sources) >= 30 and not sources.duplicated([*KEY, "source"]).any()
    for exchange, market in table.groupby("exchange"):
        ranked = read(f"{exchange}_ranking.csv")
        assert ranked.mentions.is_monotonic_decreasing
        assert ranked.code.tolist() == market.code.tolist()
        assert np.allclose(
            ranked.forecast_close,
            ranked.reference_close * (1 + ranked.forecast_return),
            equal_nan=True,
        )
    social = (
        sources.loc[sources.source != "Exa news"].groupby(KEY).sum(numeric_only=True)
    )
    for r in table.itertuples():
        assert social.loc[(r.exchange, r.code), "items"] == r.mentions
        if r.enhanced_test_status == "pending":
            assert r.position == "Withheld"
    html = (REPORTS / "market_report.html").read_text(encoding="utf8")
    assert "__DATA__" not in html and "<script src=" not in html
    assert all(name in html for name in table.name)


def test_out_of_sample_totals():
    df = read("walk_forward.csv")
    scored = df[df.price_close.notna() & df.actual_return.notna()].copy()
    assert (
        pd.to_datetime(scored.last_training_label_utc, utc=True)
        <= pd.to_datetime(scored.cutoff_utc, utc=True)
    ).all()
    assert (
        pd.to_datetime(scored.cutoff_utc, utc=True)
        < pd.to_datetime(scored.target_available_utc, utc=True)
    ).all()
    assert df.groupby(["exchange", "target_session"]).fold.nunique().eq(1).all()
    for r in read("final_test.csv").itertuples():
        test = scored.loc[(scored.code == r.code) & (scored.fold == "test")]
        assert len(test) == r.n
        if len(test):
            assert (test.price_close - test.actual_close).abs().mean() == pytest.approx(
                r.price_mae
            )
            assert np.sign(test.price_return).eq(
                np.sign(test.actual_return)
            ).mean() * 100 == pytest.approx(r.direction_pct)


def test_research_parameters_and_times():
    for path in (REPORTS / "research").glob("*.json"):
        for r in json.loads(Path(path).read_text(encoding="utf8")):
            assert r["sources"] >= 1 and r["articles"] >= 1
            assert (
                pd.Timestamp(r["latest_observation"])
                <= pd.Timestamp(r["as_of_utc"])
                <= pd.Timestamp(r["issued_utc"])
                < pd.Timestamp(r["target_open_utc"])
            )
            model = r["price_model"]
            x = (np.array(model["current_inputs"]) - model["mean"]) / model["scale"]
            price_return = float(x @ model["coefficients"] + model["intercept"])
            assert price_return == pytest.approx(r["ridge_return"])
            shift = r["volatility_20"] * r["sensitivity"] * r["tone"]
            assert r["research_close"] == pytest.approx(
                (1 + price_return + shift) * r["reference_close"]
            )
