"""Bounded, opt-in social collection. One attempt per job per UTC day."""

import argparse
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from apify_client import ApifyClient

from ..config import ROOT, Credentials, load_assets
from .social import ACTORS, StopPilot, free_balance, inputs

WEB = "apify/web-scraper"
RAW = ROOT / "data/raw/apify"
DAUM = "https://board2.finance.daum.net/gaia/do/stock/list?bbsId=stock&objCate2=2-{code}&pageIndex={page}&viewObj=1%3A2%3A0"
MOOMOO = "https://www.moomoo.com/stock/{code}-HK/community"

PAGE = r"""
async function pageFunction(context) {
    const page = new URL(context.request.url);
    const code = context.request.userData.code;
    if (location.pathname.includes('/403') || document.querySelector('#errorTable'))
        return {error:'access', code};
    if (page.hostname === 'www.moomoo.com') {
        const links = [...document.querySelectorAll('.publish-time a[href*="/community/feed/"]')];
        const urls = [...new Set(links.map(x=>x.href.split('?')[0]))].slice(0,20);
        if (!urls.length) return {code,error:'no-links'};
        const posts = [];
        for (const url of urls) {
            if (new URL(url).origin !== page.origin) continue;
            try {
                const response = await fetch(url,{credentials:'omit',redirect:'error'});
                if (!response.ok) throw Error();
                const doc = new DOMParser().parseFromString(await response.text(),'text/html');
                const ld = JSON.parse(doc.querySelector('script[type="application/ld+json"]').textContent);
                const stats = doc.querySelector('meta[property="og:description"]')?.content || '';
                const metric = key => {
                    const count = (ld.interactionStatistic || []);
                    const hit = (Array.isArray(count)?count:[count]).find(v=>JSON.stringify(v.interactionType||'').includes(key+'Action'));
                    if (hit?.userInteractionCount != null) return Number(hit.userInteractionCount);
                    const m=stats.replace(/,/g,'').match(new RegExp('(?:^|\\s|\\|)(\\d+) '+key+'s?\\b','i'));
                    return m ? Number(m[1]) : null;
                };
                posts.push({stockCode:code,postId:url.match(/\d+$/)?.[0],url,
                    writtenAt:ld.datePublished, title:ld.headline||doc.querySelector('meta[property="og:title"]')?.content,
                    text:ld.articleBody||ld.text||doc.querySelector('.feed-detail__content-wrapper')?.innerText?.slice(0,5000),
                    likes:metric('Like'), views:metric('View'),reposts:metric('Share'),
                    authorFollowers:ld.author?.interactionStatistic?.find?.(v =>
                        JSON.stringify(v.interactionType).includes('FollowAction'))?.userInteractionCount ?? null});
            } catch {posts.push({code,error:'detail',url});}
            await new Promise(resolve=>setTimeout(resolve,600));
        }
        return posts;
    }
    const list = [...document.querySelectorAll('tr.last td.subj a[href*="articleId="]')];
    if (!list.length) return {error:'no-list', code};
    const results = [];
    for (const a of list.slice(0,context.customData.limit)) {
        const url = new URL(a.href);
        if (url.origin !== page.origin || !url.pathname.endsWith('/stock/read')) continue;
        const tr = a.closest('tr');
        const day = tr.querySelector('.datetime')?.textContent.trim();
        if (day?.includes('.') && day < context.customData.since) break;
        const count = cls => {
            const value = tr.querySelector(cls)?.textContent.trim().replace(/,/g,'');
            return value && /^\d+$/.test(value) ? Number(value) : null;
        };
        const item = {stockCode:code, postId:url.searchParams.get('articleId'), url:url.href,
            title:a.title || a.textContent.trim(), likes:count('.recom'), views:count('.cnt')};
        try {
            const response = await fetch(url, {credentials:'omit', redirect:'error'});
            if (!response.ok) throw Error();
            const doc = new DOMParser().parseFromString(await response.text(),'text/html');
            const dt = doc.querySelector('#bbsInfo .datetime')?.textContent.trim();
            const m = dt?.match(/(\d{4})\.(\d\d)\.(\d\d)\s+(\d\d:\d\d)/);
            if (m) item.writtenAt = m[1]+'-'+m[2]+'-'+m[3]+'T'+m[4]+':00+09:00';
            item.text = doc.querySelector('#bbsContent')?.textContent.trim().slice(0,10000);
        } catch {item.error='detail';}
        results.push(item);
        await new Promise(resolve=>setTimeout(resolve,450));
    }
    return results;
}
"""


def web_input(source, codes, pages=1, limit=3):
    if not 1 <= pages <= 5 or not 1 <= limit <= 30 or len(codes) * pages > 10:
        raise StopPilot("Page budget exceeded.")
    template = DAUM if source == "daum" else MOOMOO
    urls = [
        {"url": template.format(code=code, page=page), "userData": {"code": code}}
        for code in codes
        for page in range(1, pages + 1)
    ]
    return {
        "startUrls": urls,
        "pageFunction": PAGE,
        "customData": {
            "limit": limit,
            "since": (datetime.now(UTC) - timedelta(days=10)).strftime("%y.%m.%d"),
        },
        "runMode": "PRODUCTION",
        "respectRobotsTxtFile": True,
        "linkSelector": "",
        "proxyConfiguration": {"useApifyProxy": False},
        "maxRequestRetries": 0,
        "maxPagesPerCrawl": len(urls),
        "maxConcurrency": 1,
        "downloadMedia": False,
        "downloadCss": False,
        "pageLoadTimeoutSecs": 30,
        "pageFunctionTimeoutSecs": 75,
        "waitUntil": ["domcontentloaded"],
        "ignoreCorsAndCsp": False,
    }


def collect(client, job, actor_id, payload, cap, seconds=90):
    now = datetime.now(UTC)
    target = RAW / f"{now.date()}-{job}"
    if target.exists():
        raise StopPilot("Job already attempted. Check local snapshot.")
    actor = client.actor(actor_id)
    info = actor.get()
    pricing = [p for p in info.pricing_infos or [] if p.started_at <= now]
    options = {}
    if actor_id == WEB:
        if pricing or info.id != "moJRLRc85AitArpNN" or seconds > 300:
            raise StopPilot("Unexpected web scraper pricing or runtime.")
        options["memory_mbytes"] = 1024
        # Platform usage only. No event cap exists for this actor.
        reserve = Decimal("0.50")
    else:
        if (
            not pricing
            or max(pricing, key=lambda p: p.started_at).pricing_model != "PAY_PER_EVENT"
        ):
            raise StopPilot("Cannot verify event pricing.")
        reserve = Decimal(cap)
        if not 0 < reserve <= Decimal("1.30"):
            raise StopPilot("Invalid event budget.")
        options["max_total_charge_usd"] = reserve
    if free_balance(client) < reserve + Decimal("0.25"):
        raise StopPilot("Insufficient free credits including safety reserve.")
    target.mkdir(parents=True, exist_ok=False)

    def save(name, obj):
        (target / name).write_text(
            json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf8"
        )

    save(
        "request.json",
        {
            "actor": actor_id,
            "input": payload,
            "at": now.isoformat(),
            "max_usd": cap,
            "timeout": seconds,
        },
    )
    run = actor.call(
        run_input=payload,
        run_timeout=timedelta(seconds=seconds),
        wait_duration=timedelta(seconds=seconds + 30),
        restart_on_error=False,
        force_permission_level="LIMITED_PERMISSIONS",
        logger=None,
        **options,
    )
    if not run:
        raise StopPilot("Check Apify Console for run status.")
    save(
        "run.json",
        {
            "id": run.id,
            "status": run.status,
            "build": run.build_id,
            "usage_usd": run.usage_total_usd,
            "dataset": run.default_dataset_id,
            "events": run.charged_event_counts,
            "finished": run.finished_at.isoformat() if run.finished_at else None,
        },
    )
    print(job, run.status, run.usage_total_usd, flush=True)
    if run.status not in ("SUCCEEDED", "TIMED-OUT", "FAILED", "ABORTED"):
        raise StopPilot("Run still active. Check status before retrying.")
    rows = client.dataset(run.default_dataset_id).list_items(limit=1000).items
    save("raw.json", rows)
    print(len(rows), "raw rows")
    if run.status != "SUCCEEDED":
        raise StopPilot("Partial snapshot only. Inspect coverage before proceeding.")


def included_proxy(client):
    groups = client.user().get().plan.available_proxy_groups
    included = [k for k, v in groups.items() if k.startswith("BUYPROXIES") and v > 0]
    if not included:
        raise StopPilot("No included datacenter group.")
    return {"useApifyProxy": True, "apifyProxyGroups": included[:1]}


def telegram_input(extra=False, market=None):
    from pathlib import Path
    from urllib.parse import urlencode

    targets = [
        ("zaihuapd", "小米", "01810"),
        ("zaihuapd", "腾讯", "00700"),
        ("FinanceNewsDaily", "小米", "01810"),
        ("FinanceNewsDaily", "腾讯", "00700"),
        ("shinhanresearch", "기아", "000270"),
        ("shinhanresearch", "네이버", "035420"),
        ("companyreport", "기아", "000270"),
        ("companyreport", "NAVER", "035420"),
    ]
    if extra:
        targets = [
            ("xiaomiui", "Xiaomi", "01810"),
            ("xiaomiui", "sales", "01810"),
            ("meritz_research", "네이버", "035420"),
            ("crioppstockfree", "네이버", "035420"),
        ]
    if market == "hk":
        targets = [
            ("FinanceNewsDaily", "HSBC", "00005"),
            ("FinanceNewsDaily", "汇丰", "00005"),
            ("FinanceNewsDaily", "Alibaba", "09988"),
            ("FinanceNewsDaily", "阿里巴巴", "09988"),
            ("FinanceNewsDaily", "Meituan", "03690"),
            ("FinanceNewsDaily", "美团", "03690"),
            ("zaihuapd", "美团", "03690"),
            ("zaihuapd", "阿里巴巴", "09988"),
        ]
    if market == "kr":
        targets = [
            (channel, term, code)
            for channel in ("shinhanresearch", "companyreport")
            for term, code in [
                ("삼성전자", "005930"),
                ("하이닉스", "000660"),
                ("현대차", "005380"),
            ]
        ] + [
            ("meritz_research", "기아", "000270"),
            ("crioppstockfree", "기아", "000270"),
        ]
    urls = [
        {
            "url": f"https://t.me/s/{channel}?" + urlencode({"q": term}),
            "userData": {"code": code, "channel": channel, "term": term},
        }
        for channel, term, code in targets
    ]
    payload = web_input("moomoo", ["00700"])
    payload.update(
        startUrls=urls,
        maxPagesPerCrawl=len(urls),
        maxConcurrency=1,
        pageFunction=Path(__file__).with_name("telegram.js").read_text(encoding="utf8"),
        customData={"since": (datetime.now(UTC) - timedelta(days=10)).isoformat()},
    )
    return payload


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "job",
        choices=[
            "daum-dc-probe",
            "daum-main",
            "daum-history",
            "moomoo-probe",
            "moomoo-main",
            "moomoo-hk",
            "lihkg-finance",
            "lihkg-listing-recovery",
            "lihkg-threads",
            "lihkg-remaining",
            "moomoo-remaining",
            "lihkg-dc",
            "naver-sample",
            "naver-refresh",
            "telegram-public",
            "telegram-extra",
            "telegram-hk",
            "telegram-kr",
        ],
    )
    run_job(parser.parse_args().job)


def run_job(job):
    token = Credentials.load().apify_token
    if not token:
        raise StopPilot("Missing APIFY_TOKEN.")
    client = ApifyClient(token=token, max_retries=0)
    stocks = {a.code: a for a in load_assets().itertuples()}
    if job not in ("naver-sample", "naver-refresh"):
        proxy = included_proxy(client)
    if job in ("telegram-public", "telegram-extra", "telegram-hk", "telegram-kr"):
        payload = telegram_input(job == "telegram-extra", market=job.split("-")[-1])
        payload["proxyConfiguration"] = proxy
        collect(client, job, WEB, payload, None, 180)
    elif job in ("lihkg-remaining", "moomoo-remaining"):
        previous = "lihkg-threads" if job == "lihkg-remaining" else "moomoo-hk"
        directory = RAW / f"{datetime.now(UTC).date()}-{previous}"
        run = json.loads((directory / "run.json").read_text(encoding="utf8"))
        if run["status"] not in ("TIMED-OUT", "FAILED", "ABORTED", "SUCCEEDED"):
            raise StopPilot("Only interrupted jobs can resume.")
        saved = json.loads((directory / "raw.json").read_text(encoding="utf8"))
        done = {r.get("#debug", {}).get("url") for r in saved if not r.get("#error")}
        urls = json.loads((directory / "request.json").read_text(encoding="utf8"))[
            "input"
        ]["startUrls"]
        pending = [u for u in urls if u["url"] not in done]
        if not pending:
            raise StopPilot("No pending pages.")
        from pathlib import Path

        payload = web_input("moomoo", ["00700"])
        if previous == "lihkg-threads":
            payload["pageFunction"] = (
                Path(__file__).with_name("thread.js").read_text(encoding="utf8")
            )
            if not all(
                u["url"].startswith("https://lihkg.com/thread/") for u in pending
            ):
                raise StopPilot("Invalid URL.")
        elif not all(
            u["url"].startswith("https://www.moomoo.com/hant/stock/") for u in pending
        ):
            raise StopPilot("Invalid URL.")
        payload.update(
            startUrls=pending,
            maxPagesPerCrawl=len(pending),
            proxyConfiguration=proxy,
            pageFunctionTimeoutSecs=140,
            maxConcurrency=2,
        )
        collect(client, job, WEB, payload, None, 300)
    elif job.endswith("-probe"):
        source = job.split("-")[0]
        code = "005930" if source == "daum" else "00700"
        collect(
            client,
            job,
            WEB,
            dict(web_input(source, [code]), proxyConfiguration=proxy),
            None,
        )
    elif job in ("daum-main", "daum-history"):
        codes = [a.code for a in stocks.values() if a.exchange == "KRX"]
        payload = web_input(
            "daum",
            codes if job == "daum-main" else codes[:2],
            1 if job == "daum-main" else 5,
            30,
        )
        if job == "daum-history":
            payload["startUrls"] = [
                {"url": DAUM.format(code=code, page=page), "userData": {"code": code}}
                for code, last in [("005930", 7), ("000660", 4)]
                for page in range(2, last + 1)
            ]
            payload["maxPagesPerCrawl"] = len(payload["startUrls"])
            payload["maxConcurrency"] = 2
        payload["proxyConfiguration"] = proxy
        collect(client, job, WEB, payload, None, 300)
    elif job in ("moomoo-main", "moomoo-hk"):
        payload = web_input(
            "moomoo", [a.code for a in stocks.values() if a.exchange == "HKEX"]
        )
        if job == "moomoo-hk":
            for item in payload["startUrls"]:
                item["url"] = item["url"].replace("/stock/", "/hant/stock/")
            payload["maxConcurrency"] = 2
        payload["proxyConfiguration"] = proxy
        collect(client, job, WEB, payload, None, 300)
    elif job in ("lihkg-finance", "lihkg-listing-recovery", "lihkg-threads"):
        import re
        from pathlib import Path

        urls = ["https://lihkg.com/category/15"]
        script = "finance.js"
        listing = RAW / f"{datetime.now(UTC).date()}-lihkg-finance" / "raw.json"
        if job == "lihkg-listing-recovery" and (
            not listing.exists()
            or not all(
                r.get("#error") for r in json.loads(listing.read_text(encoding="utf8"))
            )
        ):
            raise StopPilot("Only recover a failed listing.")
        if job == "lihkg-threads":
            recovery = (
                listing.parent.with_name(
                    listing.parent.name.replace("finance", "listing-recovery")
                )
                / "raw.json"
            )
            if recovery.exists():
                listing = recovery
            urls = []
            for record in json.loads(listing.read_text(encoding="utf8")):
                parts = (record.get("description") or "").splitlines()
                if (
                    len(parts) < 2
                    or not parts[1].split()
                    or not parts[1].split()[0].isdigit()
                ):
                    continue
                if re.search(r"(?:1[2-9]|[2-9]\d) 日前|個月前|年前", parts[0]):
                    continue
                if re.search(
                    r"港股|收息股研究|亞里巴巴|匯豐|騰訊|滙豐|HSBC|小米|阿里|美團|中國科技股|恆指|恒指|中概|700股|9988|3690|1810|Tencent|Meituan|Xiaomi|BABA",
                    parts[-1],
                    re.IGNORECASE,
                ):
                    if not str(record.get("id", "")).isdigit():
                        continue
                    count = int(parts[1].split()[0])
                    for page in range(max(1, count - 2), count + 1):
                        urls.append(
                            f"https://lihkg.com/thread/{record['id']}/page/{page}"
                        )
            urls = list(dict.fromkeys(urls))[:18]
            if not urls:
                raise StopPilot("No matching threads.")
            script = "thread.js"
        payload = web_input("moomoo", ["00700"])
        payload.update(
            startUrls=[{"url": u} for u in urls],
            maxPagesPerCrawl=len(urls),
            proxyConfiguration=proxy,
            maxConcurrency=2,
            pageFunction=Path(__file__).with_name(script).read_text(encoding="utf8"),
        )
        collect(client, job, WEB, payload, None, 300)
    elif job == "lihkg-dc":
        payload = inputs("lihkg", stocks["00700"], datetime.now(UTC))
        payload.update(
            keywords=["騰訊", "Tencent"], maxItems=3, proxyConfiguration=proxy
        )
        collect(client, job, ACTORS["lihkg"], payload, "0.05")
    elif job in ("naver-sample", "naver-refresh"):
        payload = inputs("naver", stocks["005930"], datetime.now(UTC))
        payload.update(
            stocks=[a.code for a in stocks.values() if a.exchange == "KRX"],
            maxResults=10 if job == "naver-refresh" else 100,
        )
        collect(
            client,
            job,
            ACTORS["naver"],
            payload,
            "0.18" if job == "naver-refresh" else "1.30",
            180,
        )


if __name__ == "__main__":
    try:
        main()
    except StopPilot as e:
        raise SystemExit(str(e)) from None
    except Exception as e:  # noqa: BLE001 - keep credentials out of CLI tracebacks
        raise SystemExit(
            f"Stopped: {type(e).__name__} {getattr(e, 'type', '')}. Check run history."
        ) from None
