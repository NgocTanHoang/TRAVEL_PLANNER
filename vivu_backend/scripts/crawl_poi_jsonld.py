#!/usr/bin/env python3
"""
Targeted Schema.org JSON-LD Website Crawler for Tier 1/2 POIs with official websites.
Uses async httpx + extruct (json-ld, microdata, opengraph) + trafilatura fallback.
Respects robots.txt, enforces >= 1.5s per-domain rate limit, and skips CAPTCHAs/paywalls.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import sqlite3
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import extruct
import httpx
import trafilatura

BASE_DIR = Path(__file__).resolve().parents[1]
DEFAULT_DB_PATH = BASE_DIR / "vivudb.sqlite3"
DEFAULT_REPORT_PATH = BASE_DIR / "data_staging" / "jsonld_crawl_report.json"
USER_AGENT = "ViVuDataResearch/1.0 (+https://vivu.vn; polite open-data research)"

TARGET_SCHEMA_TYPES = {
    "touristattraction",
    "restaurant",
    "cafeorcoffeeshop",
    "foodestablishment",
    "hotel",
    "lodgingbusiness",
    "museum",
    "place",
    "localbusiness",
}

TEMPLATE_MARKERS = (
    "là địa danh nổi tiếng tại",
    "là nhà hàng tại",
    "là khách sạn tại",
)

CAPTCHA_MARKERS = (
    "cf-browser-verification",
    "cf-turnstile",
    "g-recaptcha",
    "hcaptcha",
    "verify you are human",
    "attention required! | cloudflare",
)

_HOURS_RE = re.compile(r"(\d{1,2}:\d{2})\s*[-–to]+\s*(\d{1,2}:\d{2})")


def _load_dac_diem_dict(raw: Optional[str]) -> Dict[str, Any]:
    if not raw or not str(raw).strip():
        return {}
    text = str(raw).strip()
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
        return {"legacy_notes": text}
    except (json.JSONDecodeError, TypeError, ValueError):
        return {"legacy_notes": text}


def _is_template_or_empty(text: Optional[str]) -> bool:
    if not text or not str(text).strip():
        return True
    low = str(text).strip().lower()
    return len(low) < 20 or any(m in low for m in TEMPLATE_MARKERS)


def is_captcha_or_blocked(status_code: int, html: str) -> bool:
    if status_code in (401, 403, 429, 503):
        return True
    low = (html or "")[:12000].lower()
    return any(marker in low for marker in CAPTCHA_MARKERS)


def _flatten_jsonld(items: Any) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    if isinstance(items, dict):
        if "@graph" in items and isinstance(items["@graph"], list):
            for node in items["@graph"]:
                out.extend(_flatten_jsonld(node))
        else:
            out.append(items)
    elif isinstance(items, list):
        for item in items:
            out.extend(_flatten_jsonld(item))
    return out


def _matches_schema_type(node: Dict[str, Any]) -> bool:
    raw_type = node.get("@type") or node.get("type") or ""
    types = raw_type if isinstance(raw_type, list) else [raw_type]
    for t in types:
        clean = str(t).split("/")[-1].strip().lower()
        if clean in TARGET_SCHEMA_TYPES:
            return True
    return any(k in node for k in ("openingHours", "openingHoursSpecification", "priceRange"))


def _format_opening_hours(node: Dict[str, Any]) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    raw_oh = node.get("openingHours")
    if isinstance(raw_oh, list):
        raw_oh = "; ".join(str(x) for x in raw_oh if x)
    elif raw_oh:
        raw_oh = str(raw_oh).strip()

    spec = node.get("openingHoursSpecification")
    if not raw_oh and spec:
        specs = spec if isinstance(spec, list) else [spec]
        parts = []
        for s in specs:
            if not isinstance(s, dict):
                continue
            opens = str(s.get("opens") or "").strip()
            closes = str(s.get("closes") or "").strip()
            days = s.get("dayOfWeek")
            if isinstance(days, list):
                day_str = ",".join(str(d).split("/")[-1][:3] for d in days)
            elif days:
                day_str = str(days).split("/")[-1][:3]
            else:
                day_str = ""
            if opens and closes:
                parts.append(f"{day_str} {opens[:5]}-{closes[:5]}".strip())
        if parts:
            raw_oh = "; ".join(parts[:7])

    open_hm, close_hm = None, None
    if raw_oh:
        m = _HOURS_RE.search(raw_oh)
        if m:
            open_hm, close_hm = m.group(1), m.group(2)
    return raw_oh or None, open_hm, close_hm


def extract_schema_org_from_html(html: str, base_url: str) -> Dict[str, Any]:
    """Extract Schema.org JSON-LD / Microdata / OpenGraph + trafilatura fallback description."""
    result: Dict[str, Any] = {
        "schema_type": None,
        "opening_hours": None,
        "opens": None,
        "closes": None,
        "price_range": None,
        "description": None,
        "telephone": None,
        "source": None,
    }
    if not html or not html.strip():
        return result

    try:
        extracted = extruct.extract(
            html,
            base_url=base_url,
            syntaxes=["json-ld", "microdata", "opengraph"],
            uniform=True,
        )
    except Exception:
        extracted = {}

    candidates = _flatten_jsonld(extracted.get("json-ld") or [])
    for md in extracted.get("microdata") or []:
        if isinstance(md, dict):
            props = md.get("properties") if isinstance(md.get("properties"), dict) else md
            node = dict(props)
            if md.get("type"):
                node["@type"] = md["type"]
            candidates.append(node)

    for node in candidates:
        if not _matches_schema_type(node):
            continue
        raw_t = node.get("@type") or node.get("type")
        if raw_t and not result["schema_type"]:
            result["schema_type"] = str(raw_t[0] if isinstance(raw_t, list) else raw_t).split("/")[-1]
        oh, opens, closes = _format_opening_hours(node)
        if oh and not result["opening_hours"]:
            result["opening_hours"] = oh
            result["opens"] = opens
            result["closes"] = closes
        if node.get("priceRange") and not result["price_range"]:
            result["price_range"] = str(node["priceRange"]).strip()[:64]
        if node.get("description") and not result["description"]:
            result["description"] = " ".join(str(node["description"]).split())[:500]
            result["source"] = "jsonld"
        if node.get("telephone") and not result["telephone"]:
            result["telephone"] = str(node["telephone"]).strip()[:40]

    # OpenGraph fallback
    if not result["description"]:
        for og in extracted.get("opengraph") or []:
            if isinstance(og, dict):
                desc = og.get("og:description") or og.get("description")
                if desc and len(str(desc).strip()) >= 25:
                    result["description"] = " ".join(str(desc).split())[:500]
                    result["source"] = "opengraph"
                    break

    # Trafilatura fallback
    if not result["description"]:
        try:
            body_text = trafilatura.extract(html, include_comments=False, include_tables=False)
            if body_text and len(body_text.strip()) >= 40:
                result["description"] = " ".join(body_text.split())[:320]
                result["source"] = "trafilatura"
        except Exception:
            pass

    return result


class PoliteDomainLimiter:
    def __init__(self, delay: float = 1.5):
        self.delay = max(1.5, float(delay))
        self._locks: Dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        self._last_hit: Dict[str, float] = {}
        self._robots: Dict[str, Optional[RobotFileParser]] = {}

    async def wait_and_check_robots(self, client: httpx.AsyncClient, url: str) -> bool:
        parsed = urlparse(url)
        host = (parsed.netloc or "").lower()
        if not host or parsed.scheme not in ("http", "https"):
            return False

        lock = self._locks[host]
        async with lock:
            now = time.monotonic()
            last = self._last_hit.get(host, 0.0)
            if now - last < self.delay:
                await asyncio.sleep(self.delay - (now - last))

            if host not in self._robots:
                robots_url = f"{parsed.scheme}://{host}/robots.txt"
                rp = RobotFileParser()
                try:
                    resp = await client.get(robots_url, timeout=6.0)
                    if resp.status_code == 200 and resp.text:
                        rp.parse(resp.text.splitlines())
                    else:
                        rp = None  # No robots.txt -> allowed
                except Exception:
                    rp = None
                self._robots[host] = rp
                self._last_hit[host] = time.monotonic()
                if self._robots[host] is not None:
                    await asyncio.sleep(self.delay)

            rp = self._robots.get(host)
            if rp is not None and not rp.can_fetch("ViVuDataResearch", url):
                return False
            self._last_hit[host] = time.monotonic()
            return True


async def run_crawl(args: argparse.Namespace) -> Dict[str, Any]:
    conn = sqlite3.connect(str(args.db_path))
    rows = conn.execute(
        """
        SELECT maDiaDiem, tenDiaDiem, website, moTa, gioMoCua, gioDongCua, dienThoai, dacDiem
        FROM DIADIEM
        WHERE trangThai = 'active'
          AND website IS NOT NULL
          AND (website LIKE 'http://%' OR website LIKE 'https://%')
        ORDER BY CASE WHEN dacDiem LIKE '%"data_tier": 1%' THEN 0 WHEN dacDiem LIKE '%"data_tier": 2%' THEN 1 ELSE 2 END, maDiaDiem
        """
    ).fetchall()

    candidates: List[Tuple[int, str, str, str, str, str, str, Dict[str, Any]]] = []
    for row in rows:
        pid, name, website, mo_ta, gio_mo, gio_dong, phone, dac_diem = row
        meta = _load_dac_diem_dict(dac_diem)
        if meta.get("jsonld_crawled_at"):
            continue
        candidates.append((pid, name, website.strip(), mo_ta or "", gio_mo or "", gio_dong or "", phone or "", meta))
        if len(candidates) >= args.limit:
            break

    stats: Dict[str, Any] = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "candidates_selected": len(candidates),
        "fetched_ok": 0,
        "skipped_robots_or_captcha": 0,
        "failed_network": 0,
        "schema_org_hits": 0,
        "hours_extracted": 0,
        "descriptions_updated": 0,
        "price_ranges_extracted": 0,
        "dry_run": bool(args.dry_run),
    }

    limiter = PoliteDomainLimiter(delay=args.delay)
    async with httpx.AsyncClient(
        follow_redirects=True,
        timeout=args.timeout,
        headers={"User-Agent": USER_AGENT},
    ) as client:
        for idx, (pid, name, url, mo_ta, gio_mo, gio_dong, phone, meta) in enumerate(candidates, start=1):
            allowed = await limiter.wait_and_check_robots(client, url)
            if not allowed:
                stats["skipped_robots_or_captcha"] += 1
                continue
            try:
                resp = await client.get(url)
            except Exception:
                stats["failed_network"] += 1
                continue

            ctype = (resp.headers.get("content-type") or "").lower()
            if "html" not in ctype:
                stats["skipped_robots_or_captcha"] += 1
                continue
            if is_captcha_or_blocked(resp.status_code, resp.text):
                stats["skipped_robots_or_captcha"] += 1
                continue
            if resp.status_code >= 400:
                stats["failed_network"] += 1
                continue

            stats["fetched_ok"] += 1
            parsed = extract_schema_org_from_html(resp.text, str(resp.url))

            now_iso = datetime.now(timezone.utc).isoformat()
            meta["jsonld_crawled_at"] = now_iso
            if parsed["schema_type"] or parsed["opening_hours"] or parsed["price_range"]:
                stats["schema_org_hits"] += 1
                meta["schema_org"] = {
                    "type": parsed["schema_type"],
                    "opening_hours": parsed["opening_hours"],
                    "price_range": parsed["price_range"],
                    "source": parsed["source"],
                }
            if parsed["price_range"]:
                stats["price_ranges_extracted"] += 1
                meta["price_range"] = parsed["price_range"]

            new_mo_ta = mo_ta
            if parsed["description"] and _is_template_or_empty(mo_ta):
                new_mo_ta = parsed["description"]
                meta["description_source"] = "official_website_jsonld"
                stats["descriptions_updated"] += 1

            new_open = gio_mo or parsed["opens"] or ""
            new_close = gio_dong or parsed["closes"] or ""
            if parsed["opening_hours"]:
                stats["hours_extracted"] += 1
            new_phone = phone or parsed["telephone"] or ""

            if not args.dry_run:
                conn.execute(
                    """
                    UPDATE DIADIEM
                    SET moTa = ?, gioMoCua = ?, gioDongCua = ?, dienThoai = ?, dacDiem = ?
                    WHERE maDiaDiem = ?
                    """,
                    (new_mo_ta, new_open, new_close, new_phone, json.dumps(meta, ensure_ascii=False), pid),
                )

            if idx % 10 == 0 or idx == len(candidates):
                print(f"[JSON-LD {idx}/{len(candidates)}] ok={stats['fetched_ok']} schema_hits={stats['schema_org_hits']}", flush=True)

    if not args.dry_run:
        conn.commit()
    conn.close()

    report_path = Path(args.report)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description="Targeted Schema.org JSON-LD Website Crawler")
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--delay", type=float, default=1.5)
    parser.add_argument("--timeout", type=float, default=12.0)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--db-path", default=str(DEFAULT_DB_PATH))
    parser.add_argument("--report", default=str(DEFAULT_REPORT_PATH))
    args = parser.parse_args()

    stats = asyncio.run(run_crawl(args))
    print("=== JSON-LD CRAWL SUMMARY ===")
    print(json.dumps(stats, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
