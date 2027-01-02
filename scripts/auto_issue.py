#!/usr/bin/env python3
"""
Automated Weekly Issue Generator for 《闲阅周刊》 (MyWeekly).
Designed to run unattended in GitHub Actions (free on public repos) every Friday 09:00 CST (01:00 UTC).

Data sources (all free, public, zero API keys required):
  - Hacker News API (top stories)
  - GitHub Search API (trending repositories from the last 7 days)
  - Reddit r/LocalLLaMA RSS (AI local/open-weight news)
  - IT之家 RSS (domestic AI & digital gadget news)
  - EFF Deeplinks RSS + .md endpoint (CC BY 4.0 full-text reprint)

Optional LLM enrichment (set in GitHub Actions Secrets to enable auto-translation & polishing):
  - LLM_API_KEY   (OpenAI-compatible API key)
  - LLM_BASE_URL  (default: https://api.openai.com/v1)
  - LLM_MODEL     (default: gpt-4o-mini)

Usage:
    python3 scripts/auto_issue.py [--date 2026-12-30] [--dry-run]
"""

from __future__ import annotations

import argparse
import datetime
import html
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_epub  # noqa: E402

try:
    from PIL import Image, ImageDraw, ImageFont  # type: ignore
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

UA = "MyWeeklyBot/1.0 (+https://github.com/szwgh/myweekly)"


# ---------------------------------------------------------------------------
# HTTP / Feed Helpers
# ---------------------------------------------------------------------------

def http_get(url: str, timeout: int = 15) -> Optional[str]:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except Exception as exc:
        print(f"[warn] fetch failed: {url} -> {exc}", file=sys.stderr)
        return None


def http_get_json(url: str, timeout: int = 15):
    raw = http_get(url, timeout=timeout)
    if not raw:
        return None
    try:
        return json.loads(raw)
    except Exception:
        return None


def strip_html(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text or "")
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def norm_key(title: str) -> str:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", title.lower())[:40]


def dedup_items(items: List[Dict[str, str]]) -> List[Dict[str, str]]:
    seen = set()
    out = []
    for it in items:
        key = norm_key(it.get("title", ""))
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(it)
    return out


# ---------------------------------------------------------------------------
# Optional OpenAI-Compatible Translation / Summarization
# ---------------------------------------------------------------------------

def llm_chat(system_prompt: str, user_prompt: str, max_tokens: int = 1800) -> Optional[str]:
    api_key = os.environ.get("LLM_API_KEY", "").strip()
    if not api_key:
        return None
    base_url = os.environ.get("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.environ.get("LLM_MODEL", "gpt-4o-mini").strip()
    payload = json.dumps(
        {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.3,
            "max_tokens": max_tokens,
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "User-Agent": UA,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            msg = data["choices"][0].get("message") or {}
            content = (msg.get("content") or "").strip()
            return content if content else None
    except Exception as exc:
        print(f"[warn] LLM call failed: {exc}", file=sys.stderr)
        return None


def google_translate_en_to_zh(text: str) -> Optional[str]:
    text = (text or "").strip()
    if not text:
        return None
    if len(re.findall(r"[\u4e00-\u9fff]", text)) > len(text) * 0.25:
        return text
    for client in ("gtx", "dict-chrome-ex"):
        try:
            q = urllib.parse.quote(text[:1400])
            url = f"https://translate.googleapis.com/translate_a/single?client={client}&sl=en&tl=zh-CN&dt=t&q={q}"
            raw = http_get(url, timeout=10)
            if raw:
                data = json.loads(raw)
                res = "".join(seg[0] for seg in data[0] if seg and seg[0]).strip()
                if res:
                    return res
        except Exception:
            pass
    return None


def mymemory_translate_en_to_zh(text: str) -> Optional[str]:
    text = (text or "").strip()
    if not text:
        return None
    try:
        q = urllib.parse.quote(text[:480])
        url = f"https://api.mymemory.translated.net/get?q={q}&langpair=en|zh-CN&de=szwgh@users.noreply.github.com"
        raw = http_get(url, timeout=10)
        if raw:
            data = json.loads(raw)
            tr = (data.get("responseData") or {}).get("translatedText", "").strip()
            if tr and "MYMEMORY WARNING" not in tr.upper():
                return html.unescape(tr)
    except Exception:
        pass
    return None


def free_translate_en_to_zh(text: str) -> Optional[str]:
    """Translate English -> Simplified Chinese: Google Translate -> LLM_API_KEY (fallback) -> MyMemory."""
    return translate_text(text, is_title=False)


def translate_text(text: str, is_title: bool = False) -> Optional[str]:
    if not text or not text.strip():
        return None
    if len(re.findall(r"[\u4e00-\u9fff]", text)) > len(text) * 0.25:
        return text.strip()

    # 1. Google Translate free endpoint first
    gt = google_translate_en_to_zh(text)
    if gt:
        return gt

    # 2. Fallback to configured LLM_API_KEY (e.g. SenseNova 6.9 Flash)
    if os.environ.get("LLM_API_KEY", "").strip():
        sys_p = (
            "你是专业科技周刊编辑。把下列英文标题翻译成简洁自然的简体中文，保留专有名词/模型名/项目名。只输出译文。"
            if is_title
            else "你是专业科技周刊译者。把下列英文段落忠实流畅地翻译成简体中文，保留专有名词/代码/数字。只输出译文。"
        )
        res = llm_chat(sys_p, text[:3500], max_tokens=2048)
        if res:
            return res.strip()

    # 3. Final free fallback: MyMemory
    return mymemory_translate_en_to_zh(text)


def fetch_article_paragraphs(url: str, max_paras: int = 4, max_chars: int = 1200) -> List[str]:
    """Fetch readable body paragraphs from an article URL with graceful fallback."""
    if not url or any(skip in url for skip in ("youtube.com", "youtu.be", "twitter.com", "x.com", ".pdf")):
        return []
    raw = http_get(url, timeout=12)
    if not raw:
        return []
    # Strip scripts, styles, nav, header, footer
    cleaned = re.sub(r"(?is)<(script|style|noscript|svg|nav|header|footer|aside)[^>]*>.*?</\1>", " ", raw)
    paras: List[str] = []
    total = 0
    for m in re.finditer(r"(?is)<p[^>]*>(.*?)</p>", cleaned):
        p = strip_html(m.group(1))
        if len(p) < 60:
            continue
        if any(noise in p.lower() for noise in ("cookie", "subscribe to our newsletter", "all rights reserved", "sign in to continue")):
            continue
        paras.append(p)
        total += len(p)
        if len(paras) >= max_paras or total >= max_chars:
            break
    return paras


def translate_titles_if_enabled(items: List[Dict[str, str]]) -> List[Dict[str, str]]:
    if not items:
        return items
    if os.environ.get("LLM_API_KEY", "").strip():
        numbered = "\n".join(f"{i+1}. {it['title']}" for i, it in enumerate(items))
        reply = llm_chat(
            "你是专业科技周刊编辑。把下列英文标题翻译成简洁自然的简体中文，保留专有名词/模型名/项目名。按原编号逐行输出，不要加多余说明。",
            numbered,
            max_tokens=1000,
        )
        if reply:
            mapping: Dict[int, str] = {}
            for ln in reply.splitlines():
                m = re.match(r"^\s*(\d+)\.\s*(.+?)\s*$", ln)
                if m:
                    mapping[int(m.group(1))] = m.group(2).strip()
            for i, it in enumerate(items):
                if (i + 1) in mapping:
                    it["title_orig"] = it["title"]
                    it["title"] = mapping[i + 1]
            return items

    # Free fallback per title
    for it in items:
        zh = free_translate_en_to_zh(it["title"])
        if zh and zh != it["title"]:
            it["title_orig"] = it["title"]
            it["title"] = zh
    return items


# ---------------------------------------------------------------------------
# Feed Collectors
# ---------------------------------------------------------------------------

def fetch_hn_top(limit: int = 10) -> List[Dict[str, str]]:
    ids = http_get_json("https://hacker-news.firebaseio.com/v0/topstories.json")
    if not isinstance(ids, list):
        return []
    out: List[Dict[str, str]] = []
    for sid in ids[: limit + 12]:
        if len(out) >= limit:
            break
        item = http_get_json(f"https://hacker-news.firebaseio.com/v0/item/{sid}.json", timeout=10)
        if not isinstance(item, dict) or not item.get("title"):
            continue
        url = item.get("url") or f"https://news.ycombinator.com/item?id={sid}"
        out.append(
            {
                "title": str(item["title"]).strip(),
                "url": str(url),
                "source": "Hacker News",
                "score": str(item.get("score", 0)),
                "comments": str(item.get("descendants", 0)),
            }
        )
    return dedup_items(out)


def fetch_github_trending(days: int = 7, limit: int = 10) -> List[Dict[str, str]]:
    since = (datetime.date.today() - datetime.timedelta(days=days)).isoformat()
    q = urllib.parse.quote(f"created:>{since}")
    url = f"https://api.github.com/search/repositories?q={q}&sort=stars&order=desc&per_page={limit}"
    data = http_get_json(url)
    if not isinstance(data, dict):
        return []
    out: List[Dict[str, str]] = []
    for repo in data.get("items", [])[:limit]:
        out.append(
            {
                "name": str(repo.get("full_name", "")),
                "lang": str(repo.get("language") or "General"),
                "stars": str(repo.get("stargazers_count", 0)),
                "desc": strip_html(str(repo.get("description") or "开源新项目")),
                "url": str(repo.get("html_url", "")),
            }
        )
    return out


def fetch_rss_items(url: str, source: str, limit: int = 6) -> List[Dict[str, str]]:
    xml_text = http_get(url)
    if not xml_text:
        return []
    out: List[Dict[str, str]] = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []

    # RSS 2.0 <item>
    for item in root.findall(".//item")[:limit]:
        title = strip_html(item.findtext("title") or "")
        link = (item.findtext("link") or "").strip()
        desc = strip_html(item.findtext("description") or "")[:180]
        if title and link:
            out.append({"title": title, "url": link, "desc": desc, "source": source})
    if out:
        return dedup_items(out)

    # Atom <entry>
    ns = {"a": "http://www.w3.org/2005/Atom"}
    for entry in root.findall(".//a:entry", ns)[:limit]:
        title = strip_html(entry.findtext("a:title", default="", namespaces=ns))
        link_el = entry.find("a:link", ns)
        link = link_el.attrib.get("href", "").strip() if link_el is not None else ""
        if title and link:
            out.append({"title": title, "url": link, "desc": "", "source": source})
    return dedup_items(out)


CC_LONGFORM_SOURCES = [
    {
        "key": "owid",
        "name": "Our World in Data",
        "feed": "https://ourworldindata.org/atom.xml",
        "license": "CC BY 4.0",
        "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "kind": "atom",
    },
    {
        "key": "mozilla",
        "name": "Mozilla Hacks",
        "feed": "https://hacks.mozilla.org/feed/",
        "license": "CC BY-SA 3.0",
        "license_url": "https://creativecommons.org/licenses/by-sa/3.0/",
        "kind": "rss",
    },
    {
        "key": "wikimedia",
        "name": "Wikimedia Diff",
        "feed": "https://diff.wikimedia.org/feed/",
        "license": "CC BY-SA 4.0",
        "license_url": "https://creativecommons.org/licenses/by-sa/4.0/",
        "kind": "rss",
    },
    {
        "key": "cc",
        "name": "Creative Commons Blog",
        "feed": "https://creativecommons.org/feed/",
        "license": "CC BY 4.0",
        "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "kind": "rss",
    },
    {
        "key": "eff",
        "name": "EFF Deeplinks",
        "feed": "https://www.eff.org/rss/updates.xml",
        "license": "CC BY 4.0",
        "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "kind": "eff",
    },
]


def fetch_eff_cc_article(used_urls: set) -> Optional[Dict[str, str]]:
    xml_text = http_get("https://www.eff.org/rss/updates.xml")
    if not xml_text:
        return None
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return None

    for item in root.findall(".//item"):
        link = (item.findtext("link") or "").strip()
        if "/deeplinks/" not in link or link in used_urls:
            continue
        md_url = link.rstrip("/") + ".md"
        md_raw = http_get(md_url)
        if not md_raw or len(md_raw) < 400:
            continue
        fm, body = build_epub.split_frontmatter(md_raw)
        title = str(fm.get("title") or strip_html(item.findtext("title") or "EFF 文章")).strip()
        authors_raw = fm.get("authors", [])
        if isinstance(authors_raw, list):
            authors = "、".join(re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", str(a)) for a in authors_raw)
        else:
            authors = str(authors_raw or "EFF")
        date_str = str(fm.get("date", ""))[:10] or datetime.date.today().isoformat()
        body = re.sub(r"^#\s+.+\n+", "", body.strip()).strip()
        return {
            "source_name": "EFF Deeplinks",
            "license": "CC BY 4.0",
            "license_url": "https://creativecommons.org/licenses/by/4.0/",
            "title": title,
            "authors": authors,
            "date": date_str,
            "url": link,
            "body_md": body,
        }
    return None


def fetch_generic_cc_article(src: Dict[str, str], used_urls: set) -> Optional[Dict[str, str]]:
    if src["kind"] == "eff":
        return fetch_eff_cc_article(used_urls)

    xml_text = http_get(src["feed"], timeout=15)
    if not xml_text:
        return None
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return None

    candidates: List[Tuple[str, str, str, str]] = []  # (title, link, author, date)
    if src["kind"] == "atom":
        ns = {"a": "http://www.w3.org/2005/Atom"}
        for entry in root.findall(".//a:entry", ns)[:10]:
            t = strip_html(entry.findtext("a:title", default="", namespaces=ns))
            l_el = entry.find("a:link", ns)
            link = l_el.attrib.get("href", "").strip() if l_el is not None else ""
            author = strip_html(entry.findtext("a:author/a:name", default=src["name"], namespaces=ns))
            dt = (entry.findtext("a:updated", default="", namespaces=ns) or "")[:10]
            if t and link:
                candidates.append((t, link, author or src["name"], dt))
    else:
        ns = {"dc": "http://purl.org/dc/elements/1.1/"}
        for item in root.findall(".//item")[:10]:
            t = strip_html(item.findtext("title") or "")
            link = (item.findtext("link") or "").strip()
            author = strip_html(item.findtext("dc:creator", default=src["name"], namespaces=ns))
            dt = (item.findtext("pubDate") or "").strip()
            if t and link:
                candidates.append((t, link, author or src["name"], dt))

    for title, link, author, dt in candidates:
        if link in used_urls:
            continue
        paras = fetch_article_paragraphs(link, max_paras=16, max_chars=4500)
        if len(paras) < 3:
            continue
        return {
            "source_name": src["name"],
            "license": src["license"],
            "license_url": src["license_url"],
            "title": title,
            "authors": author,
            "date": dt or datetime.date.today().isoformat(),
            "url": link,
            "body_md": "\n\n".join(paras),
        }
    return None


def _hn_heat_score(url: str, title: str) -> Tuple[int, int]:
    """Query free HN Algolia API for real community heat (points, comments)."""
    q_url = urllib.parse.quote(url.rstrip("/"))
    data = http_get_json(f"https://hn.algolia.com/api/v1/search?query={q_url}&restrictSearchableAttributes=url&tags=story&hitsPerPage=3", timeout=8)
    best_pts, best_cmts = 0, 0
    if isinstance(data, dict):
        for hit in data.get("hits", []):
            pts = int(hit.get("points") or 0)
            cmts = int(hit.get("num_comments") or 0)
            if pts + cmts * 2 > best_pts + best_cmts * 2:
                best_pts, best_cmts = pts, cmts
    if best_pts == 0 and title:
        q_t = urllib.parse.quote(title[:80])
        data2 = http_get_json(f"https://hn.algolia.com/api/v1/search?query={q_t}&tags=story&hitsPerPage=3", timeout=8)
        if isinstance(data2, dict):
            for hit in data2.get("hits", []):
                hit_t = str(hit.get("title") or "").lower()
                if title[:24].lower() in hit_t:
                    pts = int(hit.get("points") or 0)
                    cmts = int(hit.get("num_comments") or 0)
                    if pts + cmts * 2 > best_pts + best_cmts * 2:
                        best_pts, best_cmts = pts, cmts
    return best_pts, best_cmts


def _recency_bonus(date_str: str) -> int:
    s = (date_str or "").strip()
    if not s:
        return 0
    d: Optional[datetime.date] = None
    try:
        d = datetime.date.fromisoformat(s[:10])
    except Exception:
        try:
            import email.utils
            d = email.utils.parsedate_to_datetime(s).date()
        except Exception:
            return 0
    days_ago = max(0, (datetime.date.today() - d).days)
    return max(0, 30 - days_ago)


def fetch_cc_longform(used_urls: set, issue_no: int = 0) -> Optional[Dict[str, str]]:
    """Rank unused CC BY / CC BY-SA articles across all 5 sources by real community heat + recency."""
    pool: List[Tuple[int, Dict[str, str]]] = []
    for src in CC_LONGFORM_SOURCES:
        # Gather top candidate from each source
        art = fetch_generic_cc_article(src, used_urls)
        if not art:
            continue
        pts, cmts = _hn_heat_score(art["url"], art["title"])
        score = pts + cmts * 2 + _recency_bonus(art.get("date", ""))
        art["heat_points"] = str(pts)
        art["heat_comments"] = str(cmts)
        print(f"[heat] {src['name']:22s} | score={score:4d} (pts={pts}, cmts={cmts}) | {art['title'][:50]}")
        pool.append((score, art))

    if not pool:
        return None
    pool.sort(key=lambda x: x[0], reverse=True)
    best_score, best_art = pool[0]
    print(f"[info] Selected hottest long-form: {best_art['source_name']} (score={best_score}) | {best_art['title']}")
    return best_art


# ---------------------------------------------------------------------------
# Compact E-ink Infographic Generator (<= 760px wide)
# ---------------------------------------------------------------------------

def make_github_cards_png(repos: List[Dict[str, str]], out_path: Path) -> bool:
    if not HAS_PIL or not repos:
        return False
    sp, si = build_epub._find_cjk_font(prefer_serif=False, bold=True)
    rp, ri = build_epub._find_cjk_font(prefer_serif=False, bold=False)

    def fb(sz: int):
        return ImageFont.truetype(sp, sz, index=si) if sp else ImageFont.load_default()

    def fr(sz: int):
        return ImageFont.truetype(rp, sz, index=ri) if rp else ImageFont.load_default()

    w, h = 760, 310
    im = Image.new("RGB", (w, h), (255, 255, 255))
    d = ImageDraw.Draw(im)
    d.rectangle([6, 6, w - 6, h - 6], outline=(0, 0, 0), width=2)
    d.rectangle([20, 18, 178, 42], fill=(0, 0, 0))
    d.text((30, 22), "GITHUB SPOTLIGHT", fill=(255, 255, 255), font=fb(13))
    d.text((20, 50), "本周热门开源项目卡片速览", fill=(0, 0, 0), font=fb(22))
    d.line([(20, 82), (w - 20, 82)], fill=(0, 0, 0), width=2)

    cw, ch = 350, 94
    for idx, repo in enumerate(repos[:4]):
        r, c = divmod(idx, 2)
        x = 20 + c * (cw + 20)
        y = 98 + r * (ch + 14)
        d.rectangle([x, y, x + cw, y + ch], fill=(247, 247, 247), outline=(0, 0, 0), width=1)
        d.rectangle([x, y, x + 6, y + ch], fill=(0, 0, 0))
        name = repo["name"].split("/")[-1][:18]
        d.text((x + 16, y + 10), name, fill=(0, 0, 0), font=fb(17))
        tag = f"{repo['lang']} · ★{repo['stars']}"[:18]
        tb = d.textbbox((0, 0), tag, font=fr(12))
        d.rectangle([x + cw - (tb[2] - tb[0]) - 22, y + 12, x + cw - 10, y + 30], fill=(225, 225, 225))
        d.text((x + cw - (tb[2] - tb[0]) - 16, y + 14), tag, fill=(30, 30, 30), font=fr(12))
        desc_lines = build_epub._wrap_text(d, repo["desc"][:48], fr(13), cw - 28)[:2]
        yy = y + 40
        for ln in desc_lines:
            d.text((x + 16, yy), ln, fill=(50, 50, 50), font=fr(13))
            yy += 22

    out_path.parent.mkdir(parents=True, exist_ok=True)
    im.save(out_path, format="PNG", optimize=True)
    return True


def make_stats_png(date_str: str, n_news: int, n_hn: int, n_gh: int, out_path: Path) -> bool:
    if not HAS_PIL:
        return False
    sp, si = build_epub._find_cjk_font(prefer_serif=False, bold=True)
    rp, ri = build_epub._find_cjk_font(prefer_serif=False, bold=False)

    def fb(sz: int):
        return ImageFont.truetype(sp, sz, index=si) if sp else ImageFont.load_default()

    def fr(sz: int):
        return ImageFont.truetype(rp, sz, index=ri) if rp else ImageFont.load_default()

    w, h = 760, 230
    im = Image.new("RGB", (w, h), (255, 255, 255))
    d = ImageDraw.Draw(im)
    d.rectangle([6, 6, w - 6, h - 6], outline=(0, 0, 0), width=2)
    d.rectangle([20, 18, 170, 42], fill=(0, 0, 0))
    d.text((30, 22), "ISSUE SNAPSHOT", fill=(255, 255, 255), font=fb(13))
    d.text((20, 50), f"本期采集概览（{date_str}）", fill=(0, 0, 0), font=fb(21))
    d.line([(20, 82), (w - 20, 82)], fill=(0, 0, 0), width=2)

    cards = [
        (f"{n_news}", "信息新闻", "国内 + 海外去重"),
        (f"{n_hn}", "热闻 Top 10", "支持目录直达"),
        (f"{n_gh}", "GitHub 趋势", "近 7 天新星榜"),
        ("CC BY 4.0", "长文精选", "开放许可全文"),
    ]
    cw, gap = 166, 18
    for i, (val, label, sub) in enumerate(cards):
        x = 20 + i * (cw + gap)
        bg = (20, 20, 20) if i == 0 else (246, 246, 246)
        fg = (255, 255, 255) if i == 0 else (0, 0, 0)
        sf = (210, 210, 210) if i == 0 else (75, 75, 75)
        d.rectangle([x, 102, x + cw, 206], fill=bg, outline=(0, 0, 0), width=1)
        vb = d.textbbox((0, 0), val, font=fb(26 if len(val) < 6 else 18))
        d.text((x + (cw - (vb[2] - vb[0])) // 2, 118), val, fill=fg, font=fb(26 if len(val) < 6 else 18))
        lb = d.textbbox((0, 0), label, font=fb(15))
        d.text((x + (cw - (lb[2] - lb[0])) // 2, 154), label, fill=fg, font=fb(15))
        sb = d.textbbox((0, 0), sub, font=fr(12))
        d.text((x + (cw - (sb[2] - sb[0])) // 2, 180), sub, fill=sf, font=fr(12))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    im.save(out_path, format="PNG", optimize=True)
    return True


# ---------------------------------------------------------------------------
# Issue Assembly
# ---------------------------------------------------------------------------

def existing_issue_meta() -> Tuple[int, set]:
    md_root = ROOT_DIR / "md"
    max_no = 0
    used_urls = set()
    if md_root.exists():
        for f in md_root.glob("*/issue.md"):
            text = f.read_text(encoding="utf-8", errors="ignore")
            m = re.search(r"^issue:\s*(\d+)", text, re.MULTILINE)
            if m:
                max_no = max(max_no, int(m.group(1)))
            for u in re.findall(r"https://(?:www\.eff\.org/deeplinks|ourworldindata\.org|hacks\.mozilla\.org|diff\.wikimedia\.org|creativecommons\.org)/[^\s)>]+", text):
                used_urls.add(u.strip())
    return max_no, used_urls


def build_issue_markdown(date_str: str, issue_no: int) -> Tuple[Path, str]:
    dt = datetime.date.fromisoformat(date_str)
    start_dt = dt - datetime.timedelta(days=6)
    iso_week = dt.isocalendar()[1]
    period = f"{dt.year}-W{iso_week:02d} ({start_dt.strftime('%m.%d')} – {dt.strftime('%m.%d')})"

    _, used_eff_urls = existing_issue_meta()

    cn_news = fetch_rss_items("https://www.ithome.com/rss/", "IT之家", limit=6)
    reddit_ai = fetch_rss_items("https://old.reddit.com/r/LocalLLaMA/top/.rss?t=week", "Reddit r/LocalLLaMA", limit=5)
    reddit_ai = translate_titles_if_enabled(reddit_ai)
    hn_top = translate_titles_if_enabled(fetch_hn_top(limit=10))
    gh_repos = fetch_github_trending(days=7, limit=10)
    eff_art = fetch_cc_longform(used_eff_urls, issue_no)

    # Always translate non-Simplified-Chinese long-form article and keep bilingual original toggle
    eff_body = ""
    eff_orig_title = ""
    eff_orig_body = ""
    eff_title = "暂无新增开放许可长文"
    eff_meta = ""
    eff_source_name = "EFF Deeplinks"
    eff_license = "CC BY 4.0"
    eff_license_url = "https://creativecommons.org/licenses/by/4.0/"
    if eff_art:
        eff_orig_title = eff_art["title"]
        eff_orig_body = eff_art["body_md"]
        eff_title = eff_orig_title
        eff_body = eff_orig_body
        eff_source_name = eff_art.get("source_name", "EFF Deeplinks")
        eff_license = eff_art.get("license", "CC BY 4.0")
        eff_license_url = eff_art.get("license_url", "https://creativecommons.org/licenses/by/4.0/")
        eff_meta = f"作者：{eff_art['authors']} | 出处：{eff_source_name}（{eff_art['date']}） | 许可协议：{eff_license}（允许转载与翻译）"
        sample = (eff_orig_title + "\n" + eff_orig_body[:500])
        is_zh = len(re.findall(r"[\u4e00-\u9fff]", sample)) > len(sample) * 0.25
        if not is_zh:
            if os.environ.get("LLM_API_KEY", "").strip():
                tr = llm_chat(
                    "你是专业科技杂志译者。将以下英文 CC BY 4.0 文章完整忠实地翻译为自然流畅的简体中文 Markdown，保留小标题与链接，不要删减段落。",
                    f"# {eff_orig_title}\n\n{eff_orig_body[:6000]}",
                    max_tokens=3000,
                )
                if tr:
                    m_h = re.match(r"^#\s+(.+?)\n+", tr)
                    if m_h:
                        eff_title = m_h.group(1).strip() + "（全文双语译载）"
                        eff_body = tr[m_h.end():].strip()
                    else:
                        eff_body = tr
            else:
                zh_t = free_translate_en_to_zh(eff_orig_title)
                if zh_t and zh_t != eff_orig_title:
                    eff_title = zh_t + "（全文双语译载）"
                zh_blocks: List[str] = []
                for blk in re.split(r"\n{2,}", eff_orig_body):
                    b = blk.strip()
                    if not b:
                        continue
                    zh_b = free_translate_en_to_zh(b)
                    zh_blocks.append(zh_b if zh_b else b)
                if zh_blocks:
                    eff_body = "\n\n".join(zh_blocks)

    issue_dir = ROOT_DIR / "md" / date_str
    img_dir = issue_dir / "images"
    img_dir.mkdir(parents=True, exist_ok=True)

    has_stats_img = make_stats_png(date_str, len(cn_news) + len(reddit_ai), len(hn_top), len(gh_repos), img_dir / "snapshot.png")
    has_gh_img = make_github_cards_png(gh_repos, img_dir / "github_cards.png")

    highlights = []
    if cn_news:
        highlights.append(cn_news[0]["title"][:34])
    if hn_top:
        highlights.append(hn_top[0]["title"][:34])
    if gh_repos:
        highlights.append(f"GitHub 趋势：{gh_repos[0]['name']} 等 {len(gh_repos)} 个新项目")
    if eff_art:
        highlights.append(f"长文全文（CC BY 4.0）：{eff_title[:28]}")
    if not highlights:
        highlights = ["本周科技、AI 与开源动态自动汇总"]

    hl_yaml = "\n".join(f'  - "{h.replace(chr(34), chr(39))}"' for h in highlights[:5])

    # Section: 信息新闻
    news_blocks = []
    if has_stats_img:
        news_blocks.append("![本期采集概览](images/snapshot.png)\n")
    if cn_news:
        news_blocks.append("## 国内科技与数码快讯\n")
        news_blocks.append(f"> 来源：IT之家等公开 RSS | {date_str} | 阅读约 2 分钟\n")
        for it in cn_news:
            desc = f"：{it['desc']}" if it.get("desc") else ""
            news_blocks.append(f"- **[{it['title']}]({it['url']})**{desc}")
        news_blocks.append("")
    if reddit_ai:
        news_blocks.append("## 海外 AI 社区热议（r/LocalLLaMA）\n")
        news_blocks.append(f"> 来源：Reddit r/LocalLLaMA | {date_str} | 阅读约 2 分钟\n")
        for it in reddit_ai:
            news_blocks.append(f"- **[{it['title']}]({it['url']})**")
        news_blocks.append("")

    # Section: 本周热闻 Top 10（双语标题 + 拉取原文摘要翻译 + 默认中文 + 折叠英文原文）
    top10_lines = [
        "## 本周全网热度 Top 10\n",
        f"> 来源：Hacker News 等公开榜单（已去重，默认中文，支持展开英文原文） | {date_str} | 阅读约 6 分钟\n",
    ]
    for i, it in enumerate(hn_top, start=1):
        top10_lines.append(f"### {i}. {it['title']} {{#top-{i}}}\n")
        if it.get("title_orig"):
            top10_lines.append(f"> 原标题：{it['title_orig']}\n")
        top10_lines.append(f"热度评分：**{it['score']}** · 评论数：**{it['comments']}**\n")

        paras = fetch_article_paragraphs(it["url"], max_paras=4, max_chars=1100)
        if paras:
            zh_paras: List[str] = []
            for p in paras:
                zh_p = translate_text(p, is_title=False)
                zh_paras.append(zh_p if zh_p else p)
            top10_lines.append("\n\n".join(zh_paras) + "\n")
            top10_lines.append(":::orig 查看英文原文 / Original English")
            if it.get("title_orig"):
                top10_lines.append(f"**{it['title_orig']}**\n")
            top10_lines.append("\n\n".join(paras))
            top10_lines.append(":::\n")
        else:
            top10_lines.append(f"（该链接为视频、代码仓库或受反爬保护页面，暂未自动抓取正文，可点击下方原文链接查看。）\n")

        top10_lines.append(f"原文链接：{it['url']}\n")

    # Section: GitHub 流行趋势（双语简介：默认中文 + 英文原文）
    gh_lines = [
        "## 近 7 天热门开源项目\n",
        f"> 来源：GitHub Search API（简介已自动翻译为双语对照） | {date_str} | 阅读约 3 分钟\n",
    ]
    if has_gh_img:
        gh_lines.append("![本周热门开源项目卡片速览](images/github_cards.png)\n")
    gh_lines.append("| 项目 | 语言 | Stars | 简介（中英双语） |")
    gh_lines.append("| --- | --- | --- | --- |")
    for r in gh_repos:
        orig_desc = r["desc"].replace("|", "/")[:180].strip()
        zh_desc = translate_text(orig_desc, is_title=False)
        if zh_desc and zh_desc.strip() != orig_desc:
            bilingual = f"{zh_desc.strip()} / *{orig_desc}*"
        else:
            bilingual = orig_desc
        gh_lines.append(f"| [{r['name']}]({r['url']}) | {r['lang']} | {r['stars']} | {bilingual} |")
    gh_lines.append("")

    # Section: 长文精选（非简体中文自动翻译，默认中文 + 折叠英文原文）
    if eff_art:
        orig_title_line = f"> 原标题：{eff_orig_title}\n\n" if eff_orig_title and eff_orig_title != eff_title else ""
        orig_toggle = ""
        if eff_orig_body and eff_orig_body.strip() != eff_body.strip():
            orig_toggle = (
                "\n\n:::orig 查看英文原文 / Original English\n"
                f"**{eff_orig_title}**\n\n"
                f"{eff_orig_body}\n"
                ":::\n"
            )
        reading_block = (
            f"## {eff_title}\n\n"
            f"{orig_title_line}"
            f"> {eff_meta}\n\n"
            f"> **版权与转载说明**：本文转载自 **{eff_source_name}**，"
            f"依据 **{eff_license}** 开放许可协议发布，"
            "在注明作者、出处与许可协议的前提下允许转载与翻译。\n\n"
            f"{eff_body}"
            f"{orig_toggle}\n\n"
            f"> 原文链接：{eff_art['url']}\n"
            f"> 许可协议：{eff_license_url}\n"
        )
    else:
        reading_block = (
            "## 本期开放许可长文导读\n\n"
            f"> {date_str}\n\n"
            "本周暂无新增开放许可长文，可访问 Our World in Data、Mozilla Hacks、Wikimedia Diff、Creative Commons 或 EFF Deeplinks 浏览往期长文。\n\n"
            "> 原文链接：https://ourworldindata.org/\n"
        )

    md_content = f"""---
title: "闲阅周刊"
subtitle: "信息新闻 · 热闻 Top 10 · 开源 · 独立开发"
issue: {issue_no}
date: "{date_str}"
period: "{period}"
editor: "闲阅周刊"
highlights:
{hl_yaml}
---

# 卷首语

本期（No.{issue_no:03d}）由云端定时任务于 `{date_str}` 自动收集整理。打开封面后即为可点击总目录，点击任意标题直达后顺序翻页即可；每个大标题旁均附 **`← 返回目录`** 方便随时跳转。

---

# [section:news] 信息新闻
> Reddit、国内科技媒体等渠道的 AI 前沿动态与新奇数码产品新闻

{chr(10).join(news_blocks)}
---

# [section:top10] 本周热闻 Top 10
> 目录已直通各条详情，标题旁可随时返回总目录

{chr(10).join(top10_lines)}
---

# [section:indie] 独立开发
> 独立开发者观察与每周思考

## 每周构建与分发提醒

> 来源：闲阅周刊编辑部 | {date_str} | 阅读约 1 分钟

- 本期为全自动云端出刊，如需加入个人精选产品或复盘故事，可在本地 `inbox/` 中放入链接，下次出刊时将优先编排。
- 记住：**写代码已不是瓶颈，真实场景与稳定分发才是护城河。**

---

# [section:github] GitHub 流行趋势
> 近 7 天最受关注的开源新项目

{chr(10).join(gh_lines)}
---

# [section:apps] 有趣软件与游戏
> 实用软件、效率工具与独立游戏发现

## 本周软件与工具线索

> 来源：开源社区 | {date_str} | 阅读约 1 分钟

- 本栏目建议结合每周热门项目与独立游戏榜单持续补充；你也可以随时提交 PR 或在 Issue 里推荐好玩的工具与独立游戏。

---

# [section:reading] 长文精选
> 仅收录明确允许转载（CC / 开放许可）的优质长文全文，完整注明作者、出处与许可协议

{reading_block}"""
    return issue_dir / "issue.md", md_content


def main() -> int:
    parser = argparse.ArgumentParser(description="Auto-generate a new issue of 闲阅周刊 from free public feeds.")
    parser.add_argument("--date", default=datetime.date.today().isoformat(), help="Issue date (YYYY-MM-DD)")
    parser.add_argument("--dry-run", action="store_true", help="Print markdown without writing files")
    args = parser.parse_args()

    out_path = ROOT_DIR / "md" / args.date / "issue.md"
    if out_path.exists() and not args.dry_run:
        print(f"ℹ️ {out_path} 已存在，跳过重复生成。")
        return 0

    max_no, _ = existing_issue_meta()
    issue_no = max_no + 1
    out_path, md_content = build_issue_markdown(args.date, issue_no)
    if args.dry_run:
        print(md_content[:1500])
        return 0

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(md_content, encoding="utf-8")
    print(f"✅ 已自动生成源稿: {out_path} (No.{issue_no:03d})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
