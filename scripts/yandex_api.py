#!/usr/bin/env python3
"""Live Yandex data: Webmaster popular queries + Wordstat.

Secrets never go into the repo. Read from env or local .env (gitignored):
  YANDEX_WEBMASTER_TOKEN
  YANDEX_WEBMASTER_HOST_ID   (optional; auto-detect finraz.ru)
  YANDEX_CLOUD_API_KEY       (optional, Yandex Cloud Wordstat)
  YC_FOLDER_ID
  XMLRIVER_USER              (optional Wordstat proxy, only if Cloud key is absent)
  XMLRIVER_KEY
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "seo-agent" / "raw"
SITE = "https://finraz.ru"
UA = {"User-Agent": "FinPulseYandex/1.0"}
API = "https://api.webmaster.yandex.net/v4"


def load_dotenv() -> None:
    path = ROOT / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip("'").strip('"')
        if key and key not in os.environ:
            os.environ[key] = val


def save_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def http_json(url: str, headers: dict, method: str = "GET", body: bytes | None = None):
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=40) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def webmaster_token() -> str:
    load_dotenv()
    return (os.environ.get("YANDEX_WEBMASTER_TOKEN") or "").strip()


def webmaster_headers() -> dict:
    token = webmaster_token()
    if not token:
        return {}
    return {
        "Authorization": f"OAuth {token}",
        "Accept": "application/json",
        **UA,
    }


def get_user_id(headers: dict) -> int | None:
    try:
        data = http_json(f"{API}/user", headers)
        return int(data.get("user_id"))
    except Exception as exc:
        print(f"webmaster user_id skip: {exc}")
        return None


def pick_host_id(headers: dict, user_id: int) -> str | None:
    forced = (os.environ.get("YANDEX_WEBMASTER_HOST_ID") or "").strip()
    if forced:
        return forced
    try:
        data = http_json(f"{API}/user/{user_id}/hosts", headers)
    except Exception as exc:
        print(f"webmaster hosts skip: {exc}")
        return None
    hosts = data.get("hosts") or []
    prefer = []
    for h in hosts:
        hid = h.get("host_id") or ""
        ascii_url = (h.get("ascii_host_url") or h.get("unicode_host_url") or "").lower()
        if "finraz.ru" in ascii_url or "finraz.ru" in hid:
            prefer.append(hid)
    return prefer[0] if prefer else ((hosts[0].get("host_id") if hosts else None) or None)


def fetch_webmaster_popular(limit: int = 500) -> dict:
    headers = webmaster_headers()
    out = {
        "updated": date.today().isoformat(),
        "connected": False,
        "source": "webmaster-api",
        "queries": [],
        "error": None,
        "user_id": None,
        "host_id": None,
    }
    if not headers:
        out["error"] = "нет YANDEX_WEBMASTER_TOKEN"
        save_json(RAW / "webmaster-live.json", out)
        return out
    user_id = get_user_id(headers)
    if not user_id:
        out["error"] = "не удалось получить user_id"
        save_json(RAW / "webmaster-live.json", out)
        return out
    host_id = pick_host_id(headers, user_id)
    if not host_id:
        out["error"] = "host_id не найден (добавь сайт в Вебмастер или YANDEX_WEBMASTER_HOST_ID)"
        out["user_id"] = user_id
        save_json(RAW / "webmaster-live.json", out)
        return out
    params = (
        "order_by=TOTAL_SHOWS"
        "&query_indicator=TOTAL_SHOWS"
        "&query_indicator=TOTAL_CLICKS"
        "&query_indicator=AVG_SHOW_POSITION"
        f"&limit={min(500, max(1, limit))}"
    )
    url = f"{API}/user/{user_id}/hosts/{urllib.parse.quote(host_id, safe='')}/search-queries/popular?{params}"
    try:
        data = http_json(url, headers)
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")[:300]
        out["error"] = f"HTTP {exc.code}: {body}"
        out["user_id"] = user_id
        out["host_id"] = host_id
        save_json(RAW / "webmaster-live.json", out)
        return out
    except Exception as exc:
        out["error"] = str(exc)[:200]
        out["user_id"] = user_id
        out["host_id"] = host_id
        save_json(RAW / "webmaster-live.json", out)
        return out

    rows = []
    for item in data.get("queries") or []:
        text = (item.get("query_text") or "").strip()
        if not text:
            continue
        ind = item.get("indicators") or {}
        rows.append(
            {
                "query": text,
                "impressions": float(ind.get("TOTAL_SHOWS") or 0),
                "clicks": float(ind.get("TOTAL_CLICKS") or 0),
                "position": float(ind.get("AVG_SHOW_POSITION") or 0),
                "source": "webmaster-api",
            }
        )
    out.update(
        {
            "connected": True,
            "user_id": user_id,
            "host_id": host_id,
            "queries": rows,
            "date_from": data.get("date_from"),
            "date_to": data.get("date_to"),
            "count": data.get("count"),
        }
    )
    save_json(RAW / "webmaster-live.json", out)
    return out


WORDSTAT_URL = "https://searchapi.api.cloud.yandex.net/v2/wordstat/topRequests"
WORDSTAT_CAP = 20
WORDSTAT_CHECK_PHRASES = (
    "ипотечный калькулятор",
    "калькулятор отпускных",
    "калькулятор сложного процента",
    "калькулятор больничного",
    "калькулятор зарплаты на руки",
    "вычет на детей ндфл",
    "когда ндфл 15 процентов",
    "как посчитать аванс от оклада",
    "калькулятор налогового вычета",
    "калькулятор налоговой нагрузки",
)


def cloud_wordstat_credentials() -> tuple[str, str]:
    load_dotenv()
    key = (os.environ.get("YANDEX_CLOUD_API_KEY") or "").strip()
    folder = (os.environ.get("YC_FOLDER_ID") or "").strip()
    return key, folder


def redact_wordstat_text(text: str, key: str, folder: str) -> str:
    cleaned = text or ""
    for secret in (key, folder):
        if secret and len(secret) >= 6:
            cleaned = cleaned.replace(secret, "")
    cleaned = re.sub(r"Api-Key\s+\S+", "Api-Key", cleaned, flags=re.I)
    return re.sub(r"\s+", " ", cleaned).strip()


def yandex_http_error(exc: urllib.error.HTTPError, key: str, folder: str) -> str:
    raw = ""
    try:
        raw = exc.read().decode("utf-8", "replace")
    except Exception:
        raw = ""
    message = ""
    try:
        payload = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        payload = None
    if isinstance(payload, dict):
        err = payload.get("error")
        if isinstance(err, dict):
            message = str(err.get("message") or "")
        else:
            message = str(payload.get("message") or "")
    if not message:
        message = raw.strip()
    if message:
        text = f"HTTP {exc.code}: {message}"
    elif exc.code == 429:
        text = "квота"
    else:
        text = f"HTTP {exc.code}"
    return redact_wordstat_text(text, key, folder)[:300]


def fetch_wordstat_cloud(phrases: list[str], cap: int = WORDSTAT_CAP) -> dict:
    """Yandex Cloud Wordstat. Frequency is totalCount. Empty body is not zero."""
    key, folder = cloud_wordstat_credentials()
    out = {
        "updated": date.today().isoformat(),
        "connected": False,
        "source": "wordstat-api",
        "queries": [],
        "error": None if (key and folder) else "нет YANDEX_CLOUD_API_KEY/YC_FOLDER_ID",
    }
    if not key or not folder:
        return out
    rows = []
    error = None
    limit = min(int(cap or WORDSTAT_CAP), WORDSTAT_CAP)
    for index, phrase in enumerate(phrases[:limit]):
        if index:
            time.sleep(0.25)
        body = json.dumps(
            {
                "folderId": folder,
                "phrase": phrase,
                "numPhrases": 5,
                "regions": ["225"],
            },
            ensure_ascii=False,
        ).encode("utf-8")
        req = urllib.request.Request(WORDSTAT_URL, data=body, method="POST")
        req.add_header("Authorization", f"Api-Key {key}")
        req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=40) as resp:
                payload = json.loads(resp.read().decode("utf-8", "replace") or "{}")
        except urllib.error.HTTPError as exc:
            error = yandex_http_error(exc, key, folder)
            if exc.code in (400, 429):
                break
            continue
        except Exception as exc:
            error = f"{type(exc).__name__} timeout" if isinstance(exc, TimeoutError) else type(exc).__name__
            continue
        raw_count = payload.get("totalCount") if isinstance(payload, dict) else None
        if not isinstance(payload, dict) or "totalCount" not in payload or raw_count is None or raw_count == "":
            error = "пустой ответ"
            break
        try:
            freq = int(str(raw_count))
        except (TypeError, ValueError):
            error = "пустой ответ"
            break
        rows.append({"query": phrase, "freq": freq, "source": "wordstat-api"})
    out["queries"] = rows
    out["connected"] = bool(rows)
    out["error"] = None if rows and not error else error
    save_json(RAW / "wordstat-live.json", out)
    return out


def fetch_wordstat(phrases: list[str], cap: int = WORDSTAT_CAP) -> dict:
    """Cloud Wordstat when the key and folder exist. XMLRiver only without the Cloud key."""
    key, folder = cloud_wordstat_credentials()
    if key and folder:
        return fetch_wordstat_cloud(phrases, cap=cap)
    if key:
        out = {
            "updated": date.today().isoformat(),
            "connected": False,
            "source": "wordstat-api",
            "queries": [],
            "error": "нет YC_FOLDER_ID",
        }
        save_json(RAW / "wordstat-live.json", out)
        return out
    return fetch_wordstat_xmlriver(phrases, cap=cap)


def fetch_wordstat_xmlriver(phrases: list[str], cap: int = 20) -> dict:
    """Optional: XMLRiver Wordstat proxy. Without keys — empty, no crash."""
    load_dotenv()
    user = (os.environ.get("XMLRIVER_USER") or "").strip()
    key = (os.environ.get("XMLRIVER_KEY") or "").strip()
    out = {
        "updated": date.today().isoformat(),
        "connected": bool(user and key),
        "source": "xmlriver-wordstat",
        "queries": [],
        "error": None if (user and key) else "нет XMLRIVER_USER/XMLRIVER_KEY — Wordstat API пропускаем",
    }
    if not user or not key:
        save_json(RAW / "wordstat-live.json", out)
        return out
    rows = []
    for phrase in phrases[:cap]:
        params = urllib.parse.urlencode(
            {
                "user": user,
                "key": key,
                "query": phrase,
                "groupby": "10",
                "lr": "213",
                "device": "desktop",
            }
        )
        url = f"http://xmlriver.com/search_yandex/xml?{params}"
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=45) as resp:
                xml = resp.read().decode("utf-8", "replace")
        except Exception as exc:
            out["error"] = str(exc)[:160]
            continue
        # <querypassages> / <found priority="all">N</found> patterns vary; take simple ws counts
        for m in re.finditer(
            r"<phrase[^>]*>(.*?)</phrase>.*?<ws>(\d+)</ws>",
            xml,
            flags=re.I | re.S,
        ):
            q = re.sub(r"<[^>]+>", "", m.group(1)).strip()
            freq = float(m.group(2))
            if q:
                rows.append({"query": q, "freq": freq, "source": "xmlriver-wordstat"})
        if not rows:
            found = re.search(r'found[^>]*priority="all"[^>]*>(\d+)<', xml, flags=re.I)
            if found:
                rows.append({"query": phrase, "freq": float(found.group(1)), "source": "xmlriver-wordstat"})
    out["queries"] = rows
    out["connected"] = bool(rows)
    if rows:
        out["error"] = None
    save_json(RAW / "wordstat-live.json", out)
    return out


def encode_host_id(host_id: str) -> str:
    return urllib.parse.quote(host_id, safe=":")


def webmaster_context() -> dict:
    headers = webmaster_headers()
    if not headers:
        return {"headers": {}, "user_id": None, "host_id": None, "error": "нет YANDEX_WEBMASTER_TOKEN"}
    user_id = get_user_id(headers)
    if not user_id:
        return {"headers": headers, "user_id": None, "host_id": None, "error": "не удалось получить user_id"}
    host_id = pick_host_id(headers, user_id)
    if not host_id:
        return {"headers": headers, "user_id": user_id, "host_id": None, "error": "host_id не найден"}
    return {"headers": headers, "user_id": user_id, "host_id": host_id, "error": None}


def recrawl_quota(ctx: dict) -> dict:
    host = encode_host_id(ctx["host_id"])
    url = f"{API}/user/{ctx['user_id']}/hosts/{host}/recrawl/quota"
    return http_json(url, ctx["headers"])


def enqueue_recrawl(ctx: dict, page_url: str) -> dict:
    host = encode_host_id(ctx["host_id"])
    url = f"{API}/user/{ctx['user_id']}/hosts/{host}/recrawl/queue"
    body = json.dumps({"url": page_url}).encode("utf-8")
    headers = {**ctx["headers"], "Content-Type": "application/json"}
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=40) as resp:
            payload = json.loads(resp.read().decode("utf-8", "replace") or "{}")
            return {"status": resp.status, "url": page_url, **payload}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        try:
            payload = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            payload = {"body": raw[:200]}
        return {"status": exc.code, "url": page_url, "error": payload}


CALC_URLS = [
    f"{SITE}/",
    f"{SITE}/salary",
    f"{SITE}/vacation",
    f"{SITE}/sick",
    f"{SITE}/mortgage",
    f"{SITE}/zarplata-za-period",
    f"{SITE}/credit",
]


def api_get(url: str, headers: dict) -> dict:
    try:
        data = http_json(url, headers)
        return {"ok": True, "data": data}
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")[:300]
        return {"ok": False, "status": exc.code, "error": body}
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:200]}


def host_url(ctx: dict, path: str) -> str:
    host = encode_host_id(ctx["host_id"])
    return f"{API}/user/{ctx['user_id']}/hosts/{host}/{path}"


def fetch_samples(ctx: dict, path: str, pages: int = 8) -> dict:
    samples: list = []
    count = None
    error = None
    for page in range(pages):
        url = host_url(ctx, f"{path}?offset={page * 100}&limit=100")
        got = api_get(url, ctx["headers"])
        if not got.get("ok"):
            error = got.get("error") or got
            break
        data = got["data"]
        count = data.get("count", count)
        batch = data.get("samples") or []
        samples.extend(batch)
        if not batch or (count is not None and len(samples) >= int(count)):
            break
    return {"count": count, "fetched": len(samples), "samples": samples, "error": error}


def fetch_metrika(headers: dict) -> dict:
    counter = "109961609"
    base = "https://api-metrika.yandex.net/stat/v1/data"
    common = {"ids": counter, "date1": "2026-09-01", "date2": "2026-12-11", "accuracy": "1", "limit": "20"}
    totals = api_get(
        base + "?" + urllib.parse.urlencode({**common, "metrics": "ym:s:visits,ym:s:users,ym:s:pageviews"}),
        headers,
    )
    sources = api_get(
        base
        + "?"
        + urllib.parse.urlencode(
            {**common, "metrics": "ym:s:visits", "dimensions": "ym:s:lastTrafficSource"}
        ),
        headers,
    )
    pages = api_get(
        base
        + "?"
        + urllib.parse.urlencode(
            {**common, "metrics": "ym:s:visits", "dimensions": "ym:s:startURLPath", "sort": "-ym:s:visits"}
        ),
        headers,
    )
    return {"counter": counter, "totals": totals, "sources": sources, "pages": pages}


def fetch_index_report() -> dict:
    ctx = webmaster_context()
    out = {
        "updated": date.today().isoformat(),
        "error": ctx.get("error"),
        "user_id": ctx.get("user_id"),
        "host_id": ctx.get("host_id"),
    }
    if ctx.get("error"):
        save_json(RAW / "indexing-live.json", out)
        return out
    summary = api_get(host_url(ctx, "summary"), ctx["headers"])
    diagnostics = api_get(host_url(ctx, "diagnostics"), ctx["headers"])
    in_search = fetch_samples(ctx, "search-urls/in-search/samples", pages=3)
    events = fetch_samples(ctx, "search-urls/events/samples", pages=10)
    removed: dict[str, int] = {}
    removed_urls = []
    appeared = []
    for row in events.get("samples") or []:
        event = row.get("event")
        url = row.get("url") or ""
        if event == "REMOVED_FROM_SEARCH":
            reason = row.get("excluded_url_status") or "UNKNOWN"
            removed[reason] = removed.get(reason, 0) + 1
            if len(removed_urls) < 40:
                removed_urls.append(
                    {
                        "url": url,
                        "reason": reason,
                        "date": row.get("event_date"),
                        "target": row.get("target_url"),
                    }
                )
        elif event == "APPEARED_IN_SEARCH" and len(appeared) < 20:
            appeared.append({"url": url, "date": row.get("event_date")})
    in_urls = {row.get("url") for row in (in_search.get("samples") or [])}
    calcs = []
    for page in CALC_URLS:
        calcs.append({"url": page, "in_sample": page in in_urls or (page + "/") in in_urls})
    quota = None
    recrawl = []
    try:
        quota = recrawl_quota(ctx)
    except Exception as exc:
        quota = {"error": str(exc)[:200]}
    fetched = int(in_search.get("fetched") or 0)
    total = in_search.get("count")
    sample_complete = total is not None and fetched >= int(total) and not in_search.get("error")
    if in_search.get("error"):
        missing = list(CALC_URLS)
    elif sample_complete:
        missing = [row["url"] for row in calcs if not row["in_sample"]]
    else:
        missing = []
    for page in missing:
        recrawl.append(enqueue_recrawl(ctx, page))
    out.update(
        {
            "summary": summary,
            "diagnostics": diagnostics,
            "in_search_count": in_search.get("count"),
            "in_search_error": in_search.get("error"),
            "in_search_sample": [row.get("url") for row in (in_search.get("samples") or [])[:30]],
            "calculators": calcs,
            "removed_reasons": removed,
            "removed_urls": removed_urls,
            "appeared": appeared,
            "events_count": events.get("count"),
            "events_error": events.get("error"),
            "recrawl_quota": quota,
            "recrawl": recrawl,
            "metrika": fetch_metrika(ctx["headers"]),
        }
    )
    save_json(RAW / "indexing-live.json", out)
    return out


def pull_all(seed_phrases: list[str] | None = None) -> dict:
    wm = fetch_webmaster_popular()
    try:
        fetch_index_report()
    except Exception as exc:
        save_json(RAW / "indexing-live.json", {"updated": date.today().isoformat(), "error": str(exc)[:300]})
    seeds = seed_phrases or [
        "калькулятор зарплаты на руки",
        "калькулятор отпускных",
        "калькулятор больничного",
        "аванс от оклада",
        "ндфл 15 процентов",
    ]
    # Prefer top webmaster queries as Wordstat seeds when connected.
    # Checked phrases stay first so the 20-cap does not drop the live set.
    if wm.get("connected") and wm.get("queries"):
        seeds = [q["query"] for q in wm["queries"][:12]] + seeds
    seeds = list(WORDSTAT_CHECK_PHRASES) + list(seeds)
    # unique keep order
    seen = set()
    uniq = []
    for s in seeds:
        k = s.lower().strip()
        if k in seen:
            continue
        seen.add(k)
        uniq.append(s)
    ws = fetch_wordstat(uniq)
    summary = {
        "updated": date.today().isoformat(),
        "webmaster": {
            "connected": wm.get("connected"),
            "error": wm.get("error"),
            "n": len(wm.get("queries") or []),
        },
        "wordstat": {
            "connected": ws.get("connected"),
            "error": ws.get("error"),
            "n": len(ws.get("queries") or []),
        },
    }
    save_json(RAW / "yandex-pull.json", summary)
    return {"webmaster": wm, "wordstat": ws, "summary": summary}


def main() -> int:
    if "--wordstat" in sys.argv:
        rep = fetch_wordstat(list(WORDSTAT_CHECK_PHRASES))
        safe = {
            "connected": bool(rep.get("connected")),
            "error": rep.get("error"),
            "queries": [
                {"query": row.get("query"), "freq": row.get("freq")}
                for row in (rep.get("queries") or [])
            ],
        }
        print(json.dumps(safe, ensure_ascii=False))
        return 0
    rep = pull_all()
    print(json.dumps(rep["summary"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
