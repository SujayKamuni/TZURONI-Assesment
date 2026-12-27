"""Offline snapshot export. No prices or sentiment scores are inferred here."""

import argparse
import html
import json
import re
from datetime import UTC, datetime, timedelta

import pandas as pd

from ..config import ROOT, WINDOW_DAYS, load_assets
from .collect import RAW
from .social import SOURCES, queries

JOBS = {
    "naver-sample": "naver",
    "telegram-public": "telegram",
    "telegram-extra": "telegram",
    "telegram-hk": "telegram",
    "telegram-kr": "telegram",
    "naver-refresh": "naver",
    "naver-005930": "naver",
    "daum-main": "daum",
    "daum-history": "daum",
    "moomoo-main": "moomoo",
    "moomoo-hk": "moomoo",
    "lihkg-threads": "lihkg",
    "lihkg-remaining": "lihkg",
    "moomoo-remaining": "moomoo",
}
ALIASES = {
    "01810": ["小米"],
    "09988": ["亞里巴巴", "BABA"],
    "00700": ["騰訊控股"],
    "00005": ["滙控", "匯控"],
    "03690": ["美团"],
}
COLUMNS = [
    "exchange",
    "code",
    "source",
    "post_id",
    "published_utc",
    "collected_utc",
    "text",
    "likes",
    "views",
    "reposts",
    "author_followers",
    "url",
    "matched_by",
    "snapshot",
    "channel_subscribers",
    "forwarded",
    "view_display",
    "subscriber_display",
]


def match(asset, text):
    # A link to finance.naver.com is not a discussion about NAVER.
    text = html.unescape(text.replace("& #", "&#"))
    text = re.sub(
        r"\b(?:[a-z0-9-]+\.)*naver\.(?:com|me)\b", " ", text, flags=re.IGNORECASE
    )
    text = re.sub(r"https?://\S+", " ", text, flags=re.IGNORECASE)
    for term in queries(asset) + ALIASES.get(asset.code, []):
        if term.isdigit():
            continue
        if term.isascii():
            if re.search(
                r"(?<![a-zA-Z0-9])" + re.escape(term) + r"(?![a-zA-Z0-9])",
                text,
                re.IGNORECASE,
            ):
                return term
        elif term in text:
            return term
    number = str(int(asset.code)) if asset.exchange == "HKEX" else asset.code
    if asset.exchange == "KRX" and re.search(
        r"(?<![\d.])" + number + r"(?![\d.])", text
    ):
        return asset.code
    if (
        asset.exchange == "HKEX"
        and re.search(r"\$0*" + number + r"(?![\d.])", text)
        and re.search(
            "HK|港股|騰訊|美團|小米|阿里|滙豐|匯豐|HSBC|股", text, re.IGNORECASE
        )
    ):
        return asset.code
    if re.search(
        r"(?<!\d)0*" + number + r"(?:\.HK|\s*股|\.KS)(?!\d)", text, re.IGNORECASE
    ):
        return asset.code
    if (
        asset.exchange == "HKEX"
        and len(number) >= 3
        and re.search(r"(?<![\d.])0*" + number + r"(?![\d.%])", text)
        and re.search("港股|入貨|持有|買入|沽出", text)
    ):
        return asset.code
    return None


def clean_text(row, source):
    title = (row.get("title") or "").strip()
    body = (row.get("text") or "").strip()
    if source == "telegram":
        # Discard trailing attribution and navigation. A publisher byline isn't a company mention.
        body = re.sub(r"(?m)^\s*腾讯新闻(?:\s*\|.*)?\s*$", "", body)
        body = body.split("🌸 科技圈")[0].strip()
    if source == "moomoo":
        if "Follow" in body[:250]:
            body = body.partition("Follow")[2]
        if "關注" in body[:250] and " · " in body[:250]:
            body = body.partition("關注")[2]
        body = re.split(r"Disclaimer:|免責聲明|免责声明", body)[0]
        if title and title in body:
            body = body[body.index(title) :]
        elif title:
            body = title
    if source == "moomoo" and re.fullmatch(r"\$[^$]+\.HK\)\$", body.strip()):
        return ""
    if body.startswith(title):
        return body.strip()
    return (title + " " + body).strip()


def convert(row, source, assets, collected, cutoff, snapshot):
    if (
        row.get("type") == "notice"
        or row.get("error")
        or row.get("#error")
        or not row.get("postId")
    ):
        return
    try:
        stamp = datetime.fromisoformat(row["writtenAt"])
    except (KeyError, TypeError, ValueError):
        return
    if (
        collected > cutoff
        or not stamp.tzinfo
        or not cutoff - timedelta(days=WINDOW_DAYS) < stamp <= min(collected, cutoff)
    ):
        return
    text = clean_text(row, source)
    if not text:
        return
    for asset in assets:
        if source not in SOURCES[asset.exchange]:
            continue
        if source == "telegram" and asset.code != row.get("stockCode"):
            continue
        term = match(asset, text)
        if source == "telegram":
            if (
                not term
                or not row.get("channel")
                or not re.fullmatch(
                    re.escape(row["channel"]) + r"/\d+",
                    str(row["postId"]),
                    re.IGNORECASE,
                )
            ):
                continue
            if row.get("url") != "https://t.me/" + row["postId"]:
                continue
        if source != "lihkg" and asset.code != row.get("stockCode") and not term:
            continue
        # LIHKG has no ticker-specific board. Moomoo also mixes promotions into its feed.
        if source in ("lihkg", "moomoo") and not term:
            continue
        yield {
            "exchange": asset.exchange,
            "code": asset.code,
            "source": source,
            "post_id": str(row["postId"]),
            "published_utc": stamp.astimezone(UTC),
            "collected_utc": collected,
            "text": text,
            "likes": row.get("likes"),
            "views": row.get("views"),
            "reposts": row.get("reposts"),
            "author_followers": row.get("authorFollowers"),
            "url": row.get("url"),
            "matched_by": term or "board_only",
            "snapshot": snapshot,
            "channel_subscribers": row.get("channelSubscribers"),
            "forwarded": row.get("forwarded"),
            "view_display": row.get("viewsDisplay"),
            "subscriber_display": row.get("subscribersDisplay"),
        }


def export(cutoff, raw=RAW, output=ROOT / "data/processed", reports=ROOT / "reports"):
    if cutoff.tzinfo is None:
        raise ValueError("Specify a timezone-aware cutoff.")
    cutoff = cutoff.astimezone(UTC)
    assets = list(load_assets().itertuples())
    records = []
    attempts = set()
    telegram_targets = set()
    failures = set()
    pending_urls = {}
    resolved_urls = set()
    for folder in sorted(raw.glob("????-??-??-*")):
        job = folder.name[11:]
        if (
            job in ("lihkg-finance", "lihkg-listing-recovery")
            and (folder / "run.json").exists()
        ):
            listing_run = json.loads((folder / "run.json").read_text(encoding="utf8"))
            end = listing_run.get("finished")
            if (
                end
                and cutoff - timedelta(days=WINDOW_DAYS)
                <= datetime.fromisoformat(end)
                <= cutoff
            ):
                attempts.add("lihkg")
                saved = folder / "raw.json"
                if not saved.exists() or not any(
                    i.get("id") for i in json.loads(saved.read_text(encoding="utf8"))
                ):
                    failures.add("lihkg")
        if job not in JOBS or not (folder / "run.json").exists():
            continue
        source = JOBS[job]
        run = json.loads((folder / "run.json").read_text(encoding="utf8"))
        when = (
            run.get("finished")
            or json.loads((folder / "request.json").read_text(encoding="utf8"))["at"]
        )
        collected = datetime.fromisoformat(when)
        if not cutoff - timedelta(days=WINDOW_DAYS) <= collected <= cutoff:
            continue
        if job not in ("naver-005930", "daum-history"):
            attempts.add(source)
        if not (folder / "raw.json").exists():
            failures.add(source)
        if (folder / "request.json").exists():
            request = json.loads((folder / "request.json").read_text(encoding="utf8"))
            urls = request["input"].get("startUrls", [])
            if source == "telegram":
                telegram_targets.update(u.get("userData", {}).get("code") for u in urls)
            if urls and source in ("moomoo", "lihkg"):
                for item in urls:
                    pending_urls[item["url"]] = source
            elif run["status"] != "SUCCEEDED":
                failures.add(source)
        elif run["status"] != "SUCCEEDED":
            failures.add(source)
        if not (folder / "raw.json").exists():
            continue
        for row in json.loads((folder / "raw.json").read_text(encoding="utf8")):
            address = row.get("#debug", {}).get("url")
            if row.get("#error") or row.get("error"):
                if address not in pending_urls:
                    failures.add(source)
                continue
            if address:
                resolved_urls.add(address)
            seen = (
                datetime.fromisoformat(row["scrapedAt"])
                if row.get("scrapedAt")
                else collected
            )
            records.extend(convert(row, source, assets, seen, cutoff, folder.name))
    failures.update(
        source for url, source in pending_urls.items() if url not in resolved_urls
    )
    posts = pd.DataFrame(records, columns=COLUMNS).sort_values(
        "collected_utc", kind="stable"
    )
    posts = posts.drop_duplicates(["source", "code", "post_id"]).sort_values(
        ["code", "source", "published_utc"]
    )
    for name in [
        "likes",
        "reposts",
        "views",
        "author_followers",
        "channel_subscribers",
    ]:
        counts = pd.to_numeric(posts[name], errors="coerce")
        posts[name] = counts.where(counts.ge(0) & counts.mod(1).eq(0)).astype("Int64")
    for name in ["published_utc", "collected_utc"]:
        posts[name] = pd.to_datetime(posts[name], utc=True)
    summary = []
    for asset in assets:
        for source in SOURCES[asset.exchange]:
            sample = posts[(posts.code == asset.code) & (posts.source == source)]
            targeted = source != "telegram" or asset.code in telegram_targets
            status = (
                "partial"
                if len(sample)
                else (
                    "not_run"
                    if source not in attempts or not targeted
                    else "unverified"
                    if source in failures
                    else "no_usable_sample"
                )
            )
            summary.append(
                {
                    "exchange": asset.exchange,
                    "code": asset.code,
                    "company": asset.name,
                    "source": source,
                    "status": status,
                    "rows": len(sample),
                    "explicit_mentions": int((sample.matched_by != "board_only").sum()),
                    "days_sampled": sample.published_utc.map(
                        lambda t: (cutoff - t) // timedelta(days=1)
                    ).nunique(),
                    "oldest_utc": sample.published_utc.min() if len(sample) else None,
                    "newest_utc": sample.published_utc.max() if len(sample) else None,
                    "window_end_utc": cutoff,
                }
            )
    output.mkdir(exist_ok=True, parents=True)
    reports.mkdir(exist_ok=True, parents=True)
    posts.to_parquet(output / "social_posts.parquet", index=False)
    coverage = pd.DataFrame(summary)
    coverage.to_csv(reports / "social_coverage.csv", index=False, encoding="utf-8-sig")
    return posts, coverage


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--as-of", type=datetime.fromisoformat, default=datetime.now(UTC)
    )
    posts, coverage = export(parser.parse_args().as_of)
    print(
        coverage[
            ["code", "source", "status", "rows", "explicit_mentions", "days_sampled"]
        ].to_string(index=False)
    )
    print(len(posts), "stock-post records")
