"""Exa news ingestion. Offline unless an explicitly confirmed Starter run is requested."""

import argparse
import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from html import escape
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import pandas as pd
from exa_py import Exa

from ..config import ROOT, WINDOW_DAYS, Credentials, load_assets

PILOT = {"00700", "005930"}
PRICE = Decimal("0.004")
COLUMNS = [
    "exchange",
    "code",
    "title",
    "publisher",
    "url",
    "published_utc",
    "retrieved_utc",
    "excerpt",
    "matched_term",
]


class NewsStop(Exception):
    """Safe CLI error without request headers."""


def search_options(asset, now):
    return {
        "query": f"{asset.name} {asset.price_symbol} {asset.exchange} stock company news",
        "type": "lite",
        "category": "news",
        "num_results": 10,
        "contents": {"highlights": True},
        "start_published_date": (now - timedelta(days=WINDOW_DAYS)).isoformat(),
        "end_published_date": now.isoformat(),
    }


def get_snapshot(folder, asset, now, client=None):
    target = folder / f"{asset.exchange}-{asset.code}"
    path = target / "response.json"
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
    else:
        if client is None:
            raise NewsStop("Missing cached search.")
        if target.exists():
            raise NewsStop(
                f"Review the incomplete attempt for {asset.code} before retrying."
            )
        target.mkdir(parents=True, exist_ok=False)
        options = search_options(asset, now)
        (target / "request.json").write_text(
            json.dumps(options, ensure_ascii=False), encoding="utf-8"
        )
        response = client.search(**options)
        data = {
            "request_id": response.request_id,
            "retrieved": datetime.now(UTC).isoformat(),
            "cost": str(response.cost_dollars.total) if response.cost_dollars else None,
            "articles": [
                {
                    "title": r.title,
                    "url": r.url,
                    "published": r.published_date,
                    "highlights": r.highlights or [],
                }
                for r in response.results
            ],
        }
        path.write_text(
            json.dumps(data, ensure_ascii=False, default=str), encoding="utf-8"
        )
    if data["cost"] is None or not 0 <= Decimal(data["cost"]) <= PRICE:
        raise NewsStop(
            "Unexpected or missing search cost. Check Exa Billing before continuing."
        )
    return data


def articles(asset, snapshot, cutoff):
    seen = set()
    for entry in snapshot["articles"]:
        try:
            stamp = datetime.fromisoformat(entry["published"])
            url = urlsplit(entry["url"])
        except (TypeError, ValueError):
            continue
        if (
            not stamp.tzinfo
            or not cutoff - timedelta(days=WINDOW_DAYS) < stamp <= cutoff
        ):
            continue
        if (
            not url.hostname
            or url.scheme not in {"https", "http"}
            or not entry["title"]
        ):
            continue
        params = [
            (k, v)
            for k, v in parse_qsl(url.query)
            if not k.lower().startswith("utm_") and k.lower() not in ("gclid", "fbclid")
        ]
        canonical = urlunsplit(
            (url.scheme, url.netloc.lower(), url.path, urlencode(sorted(params)), "")
        )
        if canonical in seen:
            continue
        seen.add(canonical)
        excerpt = " ".join(entry["highlights"])[:1200]
        text = (entry["title"] + " " + excerpt).casefold()
        terms = [asset.name, *asset.keywords.split("|"), asset.price_symbol, asset.code]
        yield {
            "matched_term": next(
                (term for term in terms if term.casefold() in text), None
            ),
            "exchange": asset.exchange,
            "code": asset.code,
            "url": canonical,
            "publisher": url.hostname,
            "title": entry["title"],
            "published_utc": stamp.astimezone(UTC),
            "retrieved_utc": datetime.fromisoformat(snapshot["retrieved"]),
            "excerpt": excerpt,
        }


def write_index(path, frame, assets, day):
    parts = [
        """<!doctype html><html lang="en"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <title>Company news | HKEX and KRX</title>
    <style>body{font:16px/1.5 system-ui;margin:3rem auto;padding:0 5%;max-width:850px;color:#163046}
    a{color:#006557;text-decoration-thickness:1px;text-underline-offset:3px}
    h2{margin-top:2em;border-bottom:2px solid #008571}small{display:block;color:#526776}
    li{margin-bottom:1em}nav a{display:inline-block;margin:0 1em .5em 0}</style>
    <h1>Company news</h1>""",
        f"<p>HKEX and KRX · {day} UTC · Ten-day search window · {frame.url.nunique()} distinct URLs</p><nav>",
    ]
    included = [a for a in assets if a.code in set(frame.code)]
    for asset in included:
        parts.append(f'<a href="#s{asset.code}">{escape(asset.name)}</a>')
    parts.append("</nav>")
    for asset in included:
        parts.append(
            f'<h2 id="s{asset.code}">{escape(asset.name)} · {asset.code}</h2><ol>'
        )
        for row in (
            frame[frame.code == asset.code]
            .sort_values("published_utc", ascending=False)
            .itertuples()
        ):
            parts.append(
                f'<li><a rel="noreferrer" href="{escape(row.url)}">{escape(row.title)}</a>'
                f"<small>{escape(row.publisher)} · {row.published_utc:%d %b %Y %H:%M} UTC</small></li>"
            )
        parts.append("</ol>")
    path.write_text("".join(parts) + "</html>", encoding="utf8")


def run(mode, balance, now, root=ROOT, replay_date=None):
    if replay_date and mode != "replay":
        raise NewsStop("A saved date is only valid in offline replay mode.")
    assets = list(load_assets().itertuples())
    if mode == "pilot":
        assets = [a for a in assets if a.code in PILOT]
    if mode == "preview":
        print(
            "Offline preview. EXA_API_KEY:",
            "configured" if Credentials.load().exa_api_key else "missing",
        )
        for a in assets:
            print(a.code, search_options(a, now)["query"])
        return
    folder = root / "data/raw/exa" / (replay_date or now.date()).isoformat()
    client = None
    if mode != "replay":
        if balance is None or not balance.is_finite() or balance < PRICE * len(assets):
            raise NewsStop(
                "Confirm Starter and sufficient remaining free credits before live searches."
            )
        key = Credentials.load().exa_api_key
        if not key:
            raise NewsStop("EXA_API_KEY is missing.")
        client = Exa(api_key=key, timeout=30)
    results = []
    coverage = []
    for asset in assets:
        cached = (folder / f"{asset.exchange}-{asset.code}" / "response.json").exists()
        if mode == "replay" and not cached:
            continue
        snapshot = get_snapshot(folder, asset, now, client)
        request_path = folder / f"{asset.exchange}-{asset.code}" / "request.json"
        options = json.loads(request_path.read_text(encoding="utf-8"))
        cutoff = datetime.fromisoformat(options["end_published_date"])
        rows = list(articles(asset, snapshot, cutoff))
        results.extend(rows)
        coverage.append(
            {
                "exchange": asset.exchange,
                "code": asset.code,
                "returned": len(snapshot["articles"]),
                "dated_unique": len(rows),
                "mention_matches": sum(bool(r["matched_term"]) for r in rows),
                "publisher_domains": len({r["publisher"] for r in rows}),
                "window_end_utc": cutoff.isoformat(),
                "original_cost_usd": snapshot["cost"],
                "retrieved_utc": snapshot["retrieved"],
            }
        )
        print(
            asset.code,
            len(rows),
            "dated articles",
            "cached" if cached else "new search",
        )
    if not coverage:
        raise NewsStop("No cached news for this UTC date.")
    out = root / "data/processed"
    reports = root / "reports"
    out.mkdir(exist_ok=True, parents=True)
    reports.mkdir(exist_ok=True, parents=True)
    suffix = "_pilot" if len(coverage) < 10 else ""
    frame = pd.DataFrame(results, columns=COLUMNS)
    write_index(reports / f"news_index{suffix}.html", frame, assets, folder.name)
    frame.to_parquet(out / f"news{suffix}.parquet", index=False)
    pd.DataFrame(coverage).to_csv(reports / f"news_coverage{suffix}.csv", index=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "mode",
        nargs="?",
        choices=["preview", "pilot", "all", "replay"],
        default="preview",
    )
    parser.add_argument(
        "--confirmed-starter-credit",
        type=Decimal,
        help="Remaining free USD verified in Exa Billing",
    )
    parser.add_argument(
        "--date", type=date.fromisoformat, help="Replay a cached UTC date, YYYY-MM-DD"
    )
    args = parser.parse_args()
    try:
        run(
            args.mode,
            args.confirmed_starter_credit,
            datetime.now(UTC),
            replay_date=args.date,
        )
    except NewsStop as exc:
        raise SystemExit(str(exc)) from None
    except Exception as exc:  # noqa: BLE001 - avoid printing sensitive SDK errors
        raise SystemExit(
            f"Stopped ({type(exc).__name__}). Review Exa usage before retrying."
        ) from None
