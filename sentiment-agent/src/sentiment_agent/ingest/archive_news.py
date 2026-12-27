"""One fixed set of Exa Lite historical windows, isolated from today's live sample."""

import argparse
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from time import sleep

import requests

from ..config import ROOT, Credentials, load_assets
from .news import PRICE, NewsStop, search_options

END = datetime(2026, 12, 16, tzinfo=UTC)
DAYS = 18
WINDOWS = 5


def plan(root):
    base = root / "data/raw/reconstruction/exa"
    for j in range(WINDOWS):
        end = END - timedelta(days=DAYS * j)
        for a in load_assets(root / "config/assets.csv").itertuples():
            opt = search_options(a, end)
            opt["start_published_date"] = (end - timedelta(days=DAYS)).isoformat()
            for k, alias in [
                ("start_published_date", "startPublishedDate"),
                ("end_published_date", "endPublishedDate"),
                ("num_results", "numResults"),
            ]:
                opt[alias] = opt.pop(k)
            yield base / f"{end.date()}-{a.code}", opt


def cost(record):
    value = record.get("costDollars", {}).get("total")
    if value is None or not Decimal(0) <= Decimal(str(value)) <= PRICE:
        raise NewsStop("Unconfirmed Exa cost. Check usage before proceeding.")
    return Decimal(str(value))


def fetch(credit, root=ROOT):
    jobs = []
    for path, options in plan(root):
        if path.exists():
            result = path / "response.json"
            if not result.exists():
                raise NewsStop("Review incomplete attempt. No retries.")
            cost(json.loads(result.read_text(encoding="utf8")))
        else:
            jobs.append((path, options))
    if not jobs:
        print("Archive complete")
        return
    if (
        len(jobs) > 50
        or PRICE != Decimal("0.004")
        or credit is None
        or not credit.is_finite()
        or credit < PRICE * len(jobs)
    ):
        raise NewsStop(
            "Confirm the Exa Starter free balance and disabled recharge first."
        )
    key = Credentials.load().exa_api_key
    if not key:
        raise NewsStop("Missing local Exa key.")
    total = Decimal(0)
    with requests.Session() as client:
        for i, (path, options) in enumerate(jobs, 1):
            path.mkdir(parents=True, exist_ok=False)
            (path / "request.json").write_text(
                json.dumps(options, ensure_ascii=False), encoding="utf8"
            )
            # Disable redirects and retries. No credentials go into files or console output.
            try:
                response = client.post(
                    "https://api.exa.ai/search",
                    headers={"x-api-key": key},
                    json=options,
                    allow_redirects=False,
                    timeout=25,
                )
                if response.status_code != 200:
                    raise NewsStop(
                        f"Stopped on Exa status {response.status_code}. Check provider history."
                    )
                data = response.json()
            except (requests.RequestException, ValueError):
                raise NewsStop(
                    "Incomplete Exa request. Review the attempt before continuing."
                ) from None
            record = {
                "costDollars": data.get("costDollars") or {},
                "retrieved": datetime.now(UTC).isoformat(),
                "articles": [
                    {
                        k: v.get(k)
                        for k in ("title", "url", "publishedDate", "highlights")
                    }
                    for v in data.get("results", [])
                ],
            }
            (path / "response.json").write_text(
                json.dumps(record, ensure_ascii=False), encoding="utf8"
            )
            total += cost(record)
            if i % 10 == 0 or i == 1:
                print(i, "queries, verified cost", total, flush=True)
            sleep(0.65)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirmed-starter-credit", type=Decimal, required=True)
    try:
        fetch(parser.parse_args().confirmed_starter_credit)
    except NewsStop as e:
        raise SystemExit(str(e)) from None
