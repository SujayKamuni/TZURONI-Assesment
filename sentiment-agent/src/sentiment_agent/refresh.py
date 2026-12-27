"""Optional one-shot live refresh. Never schedules work or runs without an explicit mode."""

import argparse
import json
from datetime import UTC, datetime
from decimal import Decimal

from apify_client import ApifyClient

from .config import ROOT, Credentials, load_assets
from .ingest import collect, news, overnight, prices
from .ingest.social import StopPilot, free_balance
from .pipeline import rebuild

JOBS = (
    "naver-refresh",
    "daum-main",
    "moomoo-hk",
    "telegram-public",
    "telegram-extra",
    "telegram-hk",
    "telegram-kr",
    "lihkg-finance",
    "lihkg-threads",
)


def complete(folder):
    if not folder.exists():
        return False
    if not (folder / "run.json").exists() or not (folder / "raw.json").exists():
        raise StopPilot(f"Review incomplete job {folder.name} before continuing.")
    info = json.loads((folder / "run.json").read_text(encoding="utf8"))
    if info.get("status") != "SUCCEEDED":
        raise StopPilot(
            f"Review partial job {folder.name}. Offline rebuild can use partial snapshots."
        )
    return True


def refresh(mode, credit=None):
    if mode == "preopen":
        if not (ROOT / "data/raw/overnight/history/complete.txt").exists():
            overnight.fetch("history")
        overnight.fetch("us")
        overnight.fetch("sector")
        rebuild()
        return
    if mode not in ("prices", "all"):
        raise ValueError("Choose prices or all")
    now = datetime.now(UTC)
    if mode == "all":
        required = news.PRICE * len(load_assets())
        if credit is None or not credit.is_finite() or credit < required:
            raise news.NewsStop(
                "Confirm Exa Starter, no auto-recharge and sufficient included credit first."
            )
        creds = Credentials.load()
        if not creds.apify_token or not creds.exa_api_key:
            raise StopPilot("Both private keys must already be configured.")
        if free_balance(ApifyClient(token=creds.apify_token, max_retries=0)) < Decimal(
            "0.93"
        ):
            raise StopPilot("Insufficient verified Apify credits. No run started.")
    prices.run("fetch")
    if mode == "all":
        for job in JOBS:
            if datetime.now(UTC).date() != now.date():
                raise StopPilot(
                    "UTC day changed. Review the saved run before continuing."
                )
            folder = ROOT / "data/raw/apify" / f"{now.date()}-{job}"
            if not complete(folder):
                collect.run_job(job)
            if job == "lihkg-finance":
                data = json.loads((folder / "raw.json").read_text(encoding="utf8"))
                if not any(r.get("id") for r in data):
                    recovered = folder.with_name(f"{now.date()}-lihkg-listing-recovery")
                    if not complete(recovered):
                        raise StopPilot(
                            "No LIHKG listing. Review before trying lihkg-listing-recovery."
                        )
        news.run("all", credit, datetime.now(UTC))
    rebuild()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["prices", "all", "preopen"])
    parser.add_argument("--confirmed-starter-credit", type=Decimal)
    args = parser.parse_args()
    try:
        refresh(args.mode, args.confirmed_starter_credit)
    except (StopPilot, news.NewsStop) as exc:
        raise SystemExit(str(exc)) from None
    except Exception as exc:  # noqa: BLE001 - omit private vendor response details
        raise SystemExit(
            f"Stopped ({type(exc).__name__}). Review local snapshots and provider histories before retrying."
        ) from None
