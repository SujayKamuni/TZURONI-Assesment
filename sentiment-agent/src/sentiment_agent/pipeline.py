"""Local preflight and repeatable, offline end-to-end rebuild from cached snapshots."""

import argparse
import json
from datetime import UTC, date, datetime
from io import BytesIO

import exchange_calendars as xcals
import pandas as pd

from .config import CALENDARS, ROOT, WINDOW_DAYS, load_assets


def main():
    assets = load_assets()
    print(f"Offline only | Free tier | {WINDOW_DAYS}-day social window")
    for market, calendar in CALENDARS.items():
        schedule = xcals.get_calendar(calendar)
        print(
            f"{market}: {(assets.exchange == market).sum()} stocks | {calendar} | {schedule.tz}"
        )
    for folder in ("data/raw", "data/processed", "data/manifests", "reports"):
        (ROOT / folder).mkdir(parents=True, exist_ok=True)
    buffer = BytesIO()
    assets.to_parquet(buffer, index=False, engine="pyarrow")
    buffer.seek(0)
    if not pd.read_parquet(buffer).equals(assets):
        raise RuntimeError("Parquet round trip failed")
    print("Asset validation and Parquet check passed. No live data requested.")


def snapshot_dates(root):
    raw = root / "data/raw"
    price = max(raw.glob("prices/????-??-??/cutoff.txt"), default=None)
    if price is None:
        raise ValueError("Missing cached price snapshot")
    price_day = date.fromisoformat(price.parent.name)
    end = datetime.fromisoformat(price.read_text())
    assets = load_assets(root / "config/assets.csv")
    for folder in sorted((raw / "exa").glob("????-??-??"), reverse=True):
        paths = [
            folder / f"{a.exchange}-{a.code}" / "response.json"
            for a in assets.itertuples()
        ]
        if all(p.exists() for p in paths):
            news_day = date.fromisoformat(folder.name)
            end = max(
                end,
                *(
                    datetime.fromisoformat(
                        json.loads(p.read_text(encoding="utf8"))["retrieved"]
                    )
                    for p in paths
                ),
            )
            break
    else:
        raise ValueError("Need one cached Exa batch for all ten stocks")
    from .ingest.export import JOBS

    runs = []
    for path in sorted((raw / "apify").glob("*/run.json")):
        job = path.parent.name[11:]
        if job not in JOBS and job not in ("lihkg-finance", "lihkg-listing-recovery"):
            continue
        info = json.loads(path.read_text(encoding="utf8"))
        if not info.get("finished"):
            continue
        req = json.loads(path.with_name("request.json").read_text(encoding="utf8"))
        runs.append(
            {
                "job": job,
                "actor": req["actor"],
                "build": info.get("build"),
                "status": info["status"],
                "finished": info["finished"],
                "cache": path.parent.name,
            }
        )
        end = max(end, datetime.fromisoformat(info["finished"]))
    if not runs or end > datetime.now(UTC):
        raise ValueError("Missing Apify snapshots or future input timestamp")
    return price_day, news_day, end, runs


def rebuild(root=ROOT):
    from . import report
    from .features import engineering, sentiment
    from .ingest import confirmation, export, news, prices, supplement
    from .models import automakers, evaluate, forecast, preopen, research, signals
    from .prepare import dataset

    price_day, news_day, end, runs = snapshot_dates(root)
    reports = root / "reports"
    folder = root / "data/manifests"
    folder.mkdir(parents=True, exist_ok=True)
    state = {
        "snapshot": end.isoformat(),
        "price_date": str(price_day),
        "news_date": str(news_day),
        "apify": runs,
        "started": datetime.now(UTC).isoformat(),
        "completed": [],
    }
    log = folder / "rebuild.json"

    def step(name, fn, *args, **kwargs):
        state["stage"] = name
        log.write_text(json.dumps(state, indent=2), encoding="utf8")
        print("Running", name, flush=True)
        value = fn(*args, **kwargs)
        state["completed"].append(name)
        return value

    step(
        "social",
        export.export,
        end,
        root / "data/raw/apify",
        root / "data/processed",
        reports,
    )
    step("news", news.run, "replay", None, end, root, news_day)
    step("prices", prices.run, "replay", price_day, root)
    if (root / "data/raw/krx_check").is_dir():
        step("krx confirmation", confirmation.audit, root)
    if (root / "data/raw/public_supplement").is_dir():
        step("public supplement", supplement.report, root)
    step("prepare", dataset.build, root, history=True)
    step("sentiment", sentiment.run, root)
    step("features", engineering.build, root)
    step("forecast", forecast.run, root)
    step("evaluation", evaluate.run, root)
    step("signals", signals.run, root)
    issued = step("research", research.run, end, root)
    base = root / "data/raw/overnight"
    new, peers = [], None
    if (base / "history/complete.txt").exists() and any(
        base.glob("????-??-??/complete.txt")
    ):
        new = step("preopen", preopen.run, root, end)
        if any((root / "data/raw/sector").glob("????-??-??/complete.txt")):
            peers = step("automakers", automakers.run, root, end)
    if new or any((reports / "trials").glob("*.json")):
        from .models import attribution

        step("prospective comparisons", attribution.register, root)
    table = step("report", report.run, end, issued, root, new, peers)
    state.update(
        stage="complete", finished=datetime.now(UTC).isoformat(), stocks=len(table)
    )
    log.write_text(json.dumps(state, indent=2), encoding="utf8")
    print("Ready", reports / "market_report.html")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "mode", nargs="?", choices=["check", "rebuild"], default="check"
    )
    args = parser.parse_args()
    main()
    if args.mode == "rebuild":
        rebuild()
