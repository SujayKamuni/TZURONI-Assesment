"""Reproduce the fixed study offline. Only 'build' needs original private caches."""

import argparse

import numpy as np
import pandas as pd

from .config import ROOT
from .models import attribution, benchmark
from .models.automakers import SELECTED


def reference(root=ROOT):
    folder = root / "reports"
    base = pd.read_csv(folder / "preopen_predictions.csv", dtype={"code": str})
    base = base[base.period.ne("2024 check")].copy()
    if base.target_session.max() != str(benchmark.TEST_END.date()) or len(base) != 2400:
        raise ValueError(
            "Restore the December 2026 price snapshot before rebuilding the fixed study"
        )
    peers = pd.read_csv(folder / "automaker_predictions.csv", dtype={"code": str})
    kia = peers[peers.code.eq(SELECTED)].set_index("target_session")
    mask = base.code.eq(SELECTED)
    for dst, src in [
        ("preopen_return", "auto_return"),
        ("preopen_close", "auto_close"),
        ("train_rows", "train_rows"),
        ("method", "method"),
        ("last_label_utc", "last_label_utc"),
    ]:
        base.loc[mask, dst] = base.loc[mask, "target_session"].map(kia[src])
    if not np.allclose(
        base.preopen_close, base.reference_close * (1 + base.preopen_return)
    ):
        raise ValueError("Unmatched peer forecast")
    base.to_csv(
        folder / "study_reference.csv.gz",
        index=False,
        compression={"method": "gzip", "mtime": 0},
    )


def run(mode="replay", root=ROOT):
    if mode == "build":
        from .features import reconstruction, study

        reference(root)
        study.build(root)
        reconstruction.run(root)
    elif mode != "replay":
        raise ValueError("Use build or replay")
    benchmark.run(root, issue=mode == "build")
    attribution.replay(root)
    if mode == "build":
        attribution.register(root)
    else:
        attribution.track(root)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "mode", choices=["replay", "build"], default="replay", nargs="?"
    )
    run(parser.parse_args().mode)
