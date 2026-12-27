"""Offline by default. Explicit pilot runs are small samples, never full coverage."""

import argparse
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from apify_client import ApifyClient

from sentiment_agent.config import ROOT, WINDOW_DAYS, Credentials, load_assets

ACTORS = {
    "lihkg": "claude_code_reviewer/lihkg-scraper-en",
    "naver": "hgservices/naver-stock-discussion-scraper",
}
PILOT = {"lihkg": "00700", "naver": "005930"}
SOURCES = {"HKEX": ("lihkg", "moomoo", "telegram"), "KRX": ("naver", "daum", "telegram")}
CAP = Decimal("0.05")


class StopPilot(Exception):
    """Only use static messages here. Never include credentials or API payloads."""


def free_balance(client):
    user = client.user()
    account = user.get()
    plan = getattr(account, "plan", None)
    if (
        not plan
        or (plan.id or "").lower() != "free"
        or plan.monthly_base_price_usd != 0
        or account.is_paying is not False
    ):
        raise StopPilot("Could not verify a non-paying Free plan. No run started.")
    limits = user.limits()
    credits = Decimal(str(plan.monthly_usage_credits_usd))
    ceiling = Decimal(str(limits.limits.max_monthly_usage_usd))
    used = Decimal(str(limits.current.monthly_usage_usd))
    if not 0 <= used <= ceiling <= credits:
        raise StopPilot("Free usage ceiling not confirmed. No run started.")
    return ceiling - used


def queries(asset):
    return list(
        dict.fromkeys(
            [
                asset.code,
                "$" + asset.code,
                asset.price_symbol,
                asset.name,
                *asset.keywords.split("|"),
            ]
        )
    )


def inputs(source, asset, now):
    if source == "naver":
        start = now.astimezone(ZoneInfo("Asia/Seoul")).date() - timedelta(
            days=WINDOW_DAYS
        )
        return {"stocks": [asset.code], "maxResults": 5, "dateFrom": start.isoformat()}
    if source == "lihkg":
        return {
            "mode": "search",
            "keywords": queries(asset),
            "maxItems": 1,
            "dateFrom": f"{WINDOW_DAYS}d",
            "order": "desc_create_time",
            "aiLabels": False,
            "proxyConfiguration": {"useApifyProxy": False},
        }
    raise StopPilot("No verified actor input for this source.")


def normalize(source, asset, rows, now):
    posts = {}
    for row in rows:
        if row.get("type") == "notice":
            continue
        if source == "naver":
            if row.get("stockCode") != asset.code:
                continue
            key, time = row.get("postId"), row.get("writtenAt")
            body, url, likes = row.get("text"), row.get("url"), row.get("likes")
        elif source == "lihkg":
            key, time = row.get("thread_id"), row.get("created_at")
            body = (
                row.get("own_text")
                if row.get("own_text") is not None
                else row.get("content")
            )
            url, likes = row.get("thread_url"), row.get("like_count")
        else:
            raise StopPilot("Unsupported source.")
        try:
            stamp = datetime.fromisoformat(time)
        except (ValueError, TypeError):
            continue
        if not stamp.tzinfo or not now - timedelta(days=WINDOW_DAYS) <= stamp <= now:
            continue
        text = " ".join(filter(None, (row.get("title"), body))).strip()
        if not key or not text:
            continue
        posts[str(key)] = {
            "source": source,
            "exchange": asset.exchange,
            "code": asset.code,
            "post_id": str(key),
            "url": url,
            "text": text,
            "published_utc": stamp.astimezone(UTC).isoformat(),
            "collected_utc": now.isoformat(),
            "likes": likes,
            "views": row.get("views"),
            "reposts": row.get("reposts"),
            "author_followers": row.get("authorFollowers"),
            "match": row.get("source_query") or asset.code,
            "title_only": not bool(body),
        }
    return list(posts.values())


def pilot(client, source, asset, folder):
    if PILOT.get(source) != asset.code:
        raise StopPilot("Only the designated pilot stock is enabled.")
    now = datetime.now(UTC)
    target = folder / f"{now.date()}-{source}-{asset.code}"
    if target.exists():
        raise StopPilot(
            "Pilot already attempted today. Review the local snapshot first."
        )
    actor = client.actor(ACTORS[source])
    prices = actor.get().pricing_infos
    effective = [p for p in prices or [] if p.started_at <= now]
    if (
        not effective
        or max(effective, key=lambda p: p.started_at).pricing_model != "PAY_PER_EVENT"
    ):
        raise StopPilot("Actor pricing cannot be capped. No run started.")
    if free_balance(client) < CAP:
        raise StopPilot("Insufficient free credits. No run started.")
    payload = inputs(source, asset, now)
    target.mkdir(parents=True, exist_ok=False)

    def save(name, value):
        (target / name).write_text(
            json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    save(
        "request.json",
        {
            "actor": ACTORS[source],
            "input": payload,
            "at": now.isoformat(),
            "max_usd": str(CAP),
        },
    )
    run = actor.call(
        run_input=payload,
        max_total_charge_usd=CAP,
        run_timeout=timedelta(seconds=90),
        wait_duration=timedelta(seconds=120),
        restart_on_error=False,
        force_permission_level="LIMITED_PERMISSIONS",
        logger=None,
    )
    if not run:
        raise StopPilot("No run status received. Check Apify Console before retrying.")
    save(
        "run.json",
        {
            "id": run.id,
            "status": run.status,
            "build": run.build_id,
            "usage_usd": run.usage_total_usd,
            "dataset": run.default_dataset_id,
        },
    )
    if run.status != "SUCCEEDED":
        raise StopPilot("Run incomplete. Check Apify Console. No automatic retry.")
    if "request(s) failed" in (getattr(run, "status_message", "") or ""):
        raise StopPilot("Source request failed. This does not indicate zero mentions.")
    rows = client.dataset(run.default_dataset_id).list_items(limit=20).items
    save("raw.json", rows)
    posts = normalize(source, asset, rows, datetime.now(UTC))
    save("posts.json", posts)
    print(f"{source}: {len(posts)} usable sample rows. Coverage remains unverified.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="Read plan and usage only")
    mode.add_argument(
        "--pilot", choices=PILOT, help="Run one capped sample on the Free plan"
    )
    args = parser.parse_args()
    token = Credentials.load().apify_token
    if not args.check and not args.pilot:
        for asset in load_assets().itertuples():
            print(asset.code, *SOURCES[asset.exchange], "|", asset.price_symbol)
        print("Offline only. APIFY_TOKEN:", "configured" if token else "missing")
        return
    if not token:
        raise SystemExit("Set APIFY_TOKEN in the local .env file first.")
    try:
        client = ApifyClient(token=token, max_retries=0)
        if args.check:
            print(
                f"Verified Free plan. Remaining usage: USD {free_balance(client):.2f}"
            )
            return
        asset = next(
            a for a in load_assets().itertuples() if a.code == PILOT[args.pilot]
        )
        pilot(client, args.pilot, asset, ROOT / "data/raw/apify")
    except StopPilot as exc:
        raise SystemExit(str(exc)) from None
    except Exception as exc:  # noqa: BLE001 - keep credentials out of CLI tracebacks
        raise SystemExit(
            f"Stopped ({type(exc).__name__}). Check account permissions and run history. "
            "No automatic retry."
        ) from None


if __name__ == "__main__":
    main()
