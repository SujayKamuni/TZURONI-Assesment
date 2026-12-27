"""Public KRX end-of-day cross-checks. Keep regular and after-market observations distinct."""

import json
import re
from datetime import UTC, datetime
from time import sleep

import pandas as pd
import requests
from bs4 import BeautifulSoup

from ..config import ROOT, load_assets


def amount(value):
    price = float(str(value).replace(",", ""))
    if not 0 < price < float("inf"):
        raise ValueError("Invalid close")
    return price


def regular(html, code):
    page = BeautifulSoup(html, "html.parser")
    if not page.title or "KRX:" + code not in page.title.get_text().replace(" ", ""):
        raise ValueError("Wrong KRX security")
    table = page.select_one("table")
    if not table:
        raise ValueError("Missing KRX table")
    fields = [th.get_text(strip=True).lower() for th in table.select("thead th")]
    rows = {}
    for tr in table.select("tbody tr"):
        cells = [td.get_text(strip=True) for td in tr.select("td")]
        if len(cells) != len(fields):
            continue
        session = (
            datetime.strptime(cells[fields.index("date")], "%b %d, %Y")
            .date()
            .isoformat()
        )
        if session in rows:
            raise ValueError("Duplicated KRX session")
        rows[session] = amount(cells[fields.index("close")])
    if not rows:
        raise ValueError("No valid sessions")
    # The 6-month public table shows 50 rows per page. Read the same table's
    # remaining pages only when every visible date and raw close matches.
    for script in page.find_all("script"):
        src = script.string or ""
        match = re.search(r'cols:(\["t","o","h","l","c"(?:,"a")?,"v"\]),v:', src)
        if not match:
            continue
        columns = json.loads(match.group(1))
        arrays, _ = json.JSONDecoder().raw_decode(src[match.end() :])
        if len(arrays) != len(columns) or len(set(map(len, arrays))) != 1:
            raise ValueError("Unequal daily columns")
        dates = arrays[columns.index("t")]
        full = {
            datetime.strptime(d, "%Y-%m-%d").date().isoformat(): amount(p)
            for d, p in zip(dates, arrays[columns.index("c")], strict=True)
        }
        if len(full) != len(dates) or not rows.items() <= full.items():
            raise ValueError("Daily prices differ from visible table")
        return full
    return rows


def after_market(record, code):
    extra = record.get("overMarketPriceInfo") or {}
    if (
        record.get("itemCode") != code
        or extra.get("tradingSessionType") != "AFTER_MARKET"
        or extra.get("overMarketStatus") != "CLOSE"
    ):
        return None
    t = pd.Timestamp(extra["localTradedAt"]).tz_convert("Asia/Seoul")
    if t.hour < 20:
        return None
    return {
        "session": str(t.date()),
        "after_price": amount(extra["overPrice"]),
        "after_utc": t.tz_convert("UTC").isoformat(),
    }


def fetch(root=ROOT):
    day = datetime.now(UTC).date().isoformat()
    folder = root / "data/raw/krx_check" / day
    folder.mkdir(parents=True, exist_ok=True)
    for code in load_assets(root / "config/assets.csv").query('exchange=="KRX"').code:
        for vendor, url in [
            ("regular6m", f"https://stockanalysis.com/quote/krx/{code}/history/"),
            ("after", f"https://m.stock.naver.com/api/stock/{code}/basic"),
        ]:
            path = folder / f"{code}-{vendor}.json"
            if path.exists():
                if (
                    vendor == "regular6m"
                    and len(json.loads(path.read_text(encoding="utf8"))["data"]) == 50
                ):
                    path = folder / f"{code}-regular-table.json"
                if path.exists():
                    continue
            try:
                resp = requests.get(url, timeout=15)
                resp.raise_for_status()
                rows = (
                    regular(resp.content, code)
                    if vendor.startswith("regular")
                    else after_market(resp.json(), code)
                )
                if rows:
                    record = {
                        "code": code,
                        "url": url,
                        "observed_utc": datetime.now(UTC).isoformat(),
                        "data": rows,
                    }
                    path.write_text(json.dumps(record, indent=2), encoding="utf8")
                print(code, vendor, len(rows) if rows else "not settled", flush=True)
            except (ValueError, KeyError, requests.RequestException) as exc:
                print(code, vendor, "unavailable", type(exc).__name__, flush=True)
            sleep(0.7)


def audit(root=ROOT):
    bars = pd.read_parquet(root / "data/processed/prices.parquet")
    check = bars.loc[
        bars.exchange.eq("KRX"),
        [
            "exchange",
            "code",
            "session",
            "close",
            "reference_close",
            "close_disagreement",
        ],
    ].copy()
    observations = {}
    for path in sorted(
        (root / "data/raw/krx_check").glob("????-??-??/*.json"),
        key=lambda x: (x.parent.name, len(x.stem)),
    ):
        item = json.loads(path.read_text(encoding="utf8"))
        code = item["code"]
        when = item["observed_utc"]
        if path.stem in (
            code + "-regular",
            code + "-regular6m",
            code + "-regular-table",
        ):
            for session, price in item["data"].items():
                observations.setdefault((code, session), {}).update(
                    verified_price=price, regular_seen=when, regular_url=item["url"]
                )
        elif path.stem == code + "-after":
            r = item["data"]
            if pd.Timestamp(r["after_utc"]) <= pd.Timestamp(when):
                observations.setdefault((code, r["session"]), {}).update(
                    after_price=r["after_price"],
                    after_utc=r["after_utc"],
                    after_seen=when,
                    after_url=item["url"],
                )
    evidence = root / "config/krx_confirmed.csv"
    if evidence.exists():
        for r in pd.read_csv(evidence, dtype={"code": str}).itertuples():
            entry = observations.setdefault((r.code, r.session), {})
            if "verified_price" in entry and entry["verified_price"] != r.regular_close:
                raise ValueError("Independent market checks disagree")
            entry.update(
                verified_price=r.regular_close,
                regular_url=r.evidence_url,
                check_date=r.checked,
            )
    rows = []
    for row in check.itertuples(index=False):
        extra = observations.get((row.code, str(row.session.date())), {})
        if not extra and not row.close_disagreement:
            continue
        ok = extra.get("verified_price") == row.close
        after = extra.get("after_price") == row.reference_close
        rows.append(
            {
                **row._asdict(),
                **extra,
                "regular_confirmed": ok,
                "after_confirmed": after,
                "resolution": (
                    "separate sessions verified"
                    if ok and after and row.close_disagreement
                    else "regular close verified"
                    if ok
                    else "review"
                ),
            }
        )
    result = pd.DataFrame(rows)
    if len(result):
        result.to_csv(root / "reports/krx_confirmation.csv", index=False)
        print(
            "KRX verified",
            int(result.regular_confirmed.sum()),
            "after market",
            int(result.after_confirmed.sum()),
            flush=True,
        )
    return result


if __name__ == "__main__":
    fetch()
    audit()
