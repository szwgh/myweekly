#!/usr/bin/env python3
"""
Auto-generate:
  1. README.md issues table (between <!-- ISSUES_TABLE_START --> and <!-- ISSUES_TABLE_END -->)
  2. docs/opds.xml (OPDS 1.2 Atom catalog for KOReader & e-reader apps)
  3. docs/index.html (minimal monochrome static magazine kiosk for GitHub Pages)

Usage:
    python3 scripts/update_catalog.py
"""

from __future__ import annotations

import datetime
import html
import re
import sys
from pathlib import Path
from typing import Dict, List

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_epub  # noqa: E402

REPO_OWNER = "szwgh"
REPO_NAME = "myweekly"
BRANCH = "main"
RAW_BASE = f"https://raw.githubusercontent.com/{REPO_OWNER}/{REPO_NAME}/{BRANCH}"
BLOB_BASE = f"https://github.com/{REPO_OWNER}/{REPO_NAME}/blob/{BRANCH}"
PAGES_BASE = f"https://{REPO_OWNER}.github.io/{REPO_NAME}"


def collect_issues() -> List[Dict[str, object]]:
    md_root = ROOT_DIR / "md"
    if not md_root.exists():
        return []

    global_cfg = build_epub.load_config(ROOT_DIR / "config.yaml")
    items: List[Dict[str, object]] = []

    for issue_md in sorted(md_root.glob("*/issue.md"), reverse=True):
        slug = issue_md.parent.name
        doc = build_epub.parse_issue(issue_md, global_cfg)
        meta = doc.meta
        issue_num = meta.get("issue", 0)
        date_str = str(meta.get("date", slug))
        period = str(meta.get("period", ""))
        title = str(meta.get("title", "闲阅周刊"))
        highlights = meta.get("highlights", [])
        if not isinstance(highlights, list):
            highlights = []
        epub_path = ROOT_DIR / "epub" / f"myweekly-{slug}.epub"
        pdf_path = ROOT_DIR / "pdf" / f"myweekly-{slug}.pdf"

        items.append(
            {
                "slug": slug,
                "issue": issue_num,
                "title": title,
                "date": date_str,
                "period": period,
                "highlights": [str(h) for h in highlights],
                "has_epub": epub_path.exists(),
                "epub_kb": epub_path.stat().st_size / 1024 if epub_path.exists() else 0.0,
                "has_pdf": pdf_path.exists(),
                "pdf_kb": pdf_path.stat().st_size / 1024 if pdf_path.exists() else 0.0,
            }
        )

    items.sort(key=lambda x: (str(x["date"]), str(x["slug"])), reverse=True)
    return items


def format_issue_no(val: object) -> str:
    try:
        return f"No.{int(val):03d}"
    except Exception:
        return f"No.{val}"


def update_readme(issues: List[Dict[str, object]]) -> None:
    readme_path = ROOT_DIR / "README.md"
    if not readme_path.exists():
        return

    lines = [
        "| 期号 | 发布日期 | 核心看点 | 在线 / 下载 |",
        "| --- | --- | --- | --- |",
    ]
    for it in issues[:20]:
        no = format_issue_no(it["issue"])
        slug = str(it["slug"])
        date_str = str(it["date"])
        hl = it["highlights"]
        summary = "；".join(hl[:2]) if isinstance(hl, list) and hl else str(it["period"] or "精选合集")
        links = [f"[MD](md/{slug}/issue.md)"]
        if it["has_epub"]:
            links.append(f"[EPUB]({RAW_BASE}/epub/myweekly-{slug}.epub)")
        if it["has_pdf"]:
            links.append(f"[PDF]({RAW_BASE}/pdf/myweekly-{slug}.pdf)")
        lines.append(f"| **{no}** | `{date_str}` | {summary} | {' · '.join(links)} |")

    table_block = "<!-- ISSUES_TABLE_START -->\n" + "\n".join(lines) + "\n<!-- ISSUES_TABLE_END -->"
    text = readme_path.read_text(encoding="utf-8")

    pattern = re.compile(r"<!-- ISSUES_TABLE_START -->.*?<!-- ISSUES_TABLE_END -->", re.DOTALL)
    if pattern.search(text):
        new_text = pattern.sub(table_block, text)
    else:
        anchor = "## 三个输出目录"
        section = f"## 最新期次直达\n\n{table_block}\n\n> **KOReader / 阅读器 OPDS 订阅地址**：`{RAW_BASE}/docs/opds.xml`（启用 GitHub Pages 后也可使用 `{PAGES_BASE}/opds.xml`）\n\n"
        if anchor in text:
            new_text = text.replace(anchor, section + anchor, 1)
        else:
            new_text = text.rstrip() + "\n\n" + section

    readme_path.write_text(new_text, encoding="utf-8")


def write_opds(issues: List[Dict[str, object]]) -> None:
    docs_dir = ROOT_DIR / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)
    updated = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    entries = []
    for it in issues:
        slug = str(it["slug"])
        no = format_issue_no(it["issue"])
        title = html.escape(f"{it['title']} {no} ({it['date']})")
        date_str = str(it["date"])
        hl = it["highlights"]
        summary_text = "\n".join(f"• {h}" for h in hl) if isinstance(hl, list) and hl else ""
        summary = html.escape(summary_text)
        links = []
        if it["has_epub"]:
            links.append(
                f'    <link rel="http://opds-spec.org/acquisition" '
                f'href="{RAW_BASE}/epub/myweekly-{slug}.epub" '
                f'type="application/epub+zip" title="下载 EPUB 3" />'
            )
        if it["has_pdf"]:
            links.append(
                f'    <link rel="http://opds-spec.org/acquisition" '
                f'href="{RAW_BASE}/pdf/myweekly-{slug}.pdf" '
                f'type="application/pdf" title="下载 PDF" />'
            )
        links.append(
            f'    <link rel="alternate" href="{BLOB_BASE}/md/{slug}/issue.md" '
            f'type="text/markdown" title="查看 Markdown 源稿" />'
        )
        entries.append(
            f"""  <entry>
    <title>{title}</title>
    <id>urn:myweekly:{slug}</id>
    <updated>{date_str}T09:00:00Z</updated>
    <author><name>闲阅周刊</name></author>
    <summary type="text">{summary}</summary>
{chr(10).join(links)}
  </entry>"""
        )

    opds_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:opds="http://opds-spec.org/2010/catalog">
  <id>urn:myweekly:catalog</id>
  <title>闲阅周刊（MyWeekly）</title>
  <subtitle>专为墨水屏与平板阅读优化的开源每周电子杂志</subtitle>
  <updated>{updated}</updated>
  <author>
    <name>闲阅周刊</name>
    <uri>https://github.com/{REPO_OWNER}/{REPO_NAME}</uri>
  </author>
  <link rel="self" href="{RAW_BASE}/docs/opds.xml" type="application/atom+xml;profile=opds-catalog;kind=acquisition"/>
  <link rel="start" href="{RAW_BASE}/docs/opds.xml" type="application/atom+xml;profile=opds-catalog;kind=acquisition"/>
{chr(10).join(entries)}
</feed>
"""
    (docs_dir / "opds.xml").write_text(opds_xml, encoding="utf-8")


def write_index_html(issues: List[Dict[str, object]]) -> None:
    docs_dir = ROOT_DIR / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)

    cards = []
    for it in issues:
        slug = str(it["slug"])
        no = format_issue_no(it["issue"])
        title = html.escape(f"{it['title']} {no}")
        date_str = html.escape(str(it["date"]))
        period = html.escape(str(it["period"]))
        hl_items = "".join(f"<li>{html.escape(h)}</li>" for h in it["highlights"][:5])
        btns = [f'<a class="btn" href="{BLOB_BASE}/md/{slug}/issue.md">MD 源稿</a>']
        if it["has_epub"]:
            btns.append(f'<a class="btn btn-primary" href="{RAW_BASE}/epub/myweekly-{slug}.epub">EPUB 3 ({it["epub_kb"]:.0f} KB)</a>')
        if it["has_pdf"]:
            btns.append(f'<a class="btn" href="{RAW_BASE}/pdf/myweekly-{slug}.pdf">PDF ({it["pdf_kb"]:.0f} KB)</a>')
        cards.append(
            f"""    <article class="card">
      <div class="card-meta">{date_str}{(' · ' + period) if period else ''}</div>
      <h2>{title}</h2>
      <ul>{hl_items}</ul>
      <div class="actions">{' '.join(btns)}</div>
    </article>"""
        )

    page = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>闲阅周刊（MyWeekly）</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Noto Sans CJK SC", sans-serif; color: #111; background: #fff; max-width: 780px; margin: 0 auto; padding: 32px 20px; line-height: 1.6; }}
    header {{ border-top: 4px solid #000; border-bottom: 1px solid #000; padding: 18px 0 14px; margin-bottom: 24px; }}
    h1 {{ font-size: 2rem; margin: 0 0 6px; letter-spacing: 0.04em; }}
    .sub {{ color: #444; margin: 0; font-size: 0.95rem; }}
    .opds {{ background: #f4f4f4; border-left: 3px solid #000; padding: 10px 14px; font-size: 0.85rem; margin-bottom: 24px; word-break: break-all; }}
    .card {{ border: 1px solid #222; padding: 18px 20px; margin-bottom: 18px; }}
    .card-meta {{ font-size: 0.82rem; color: #555; }}
    .card h2 {{ margin: 4px 0 10px; font-size: 1.25rem; }}
    .card ul {{ margin: 0 0 14px; padding-left: 18px; font-size: 0.92rem; }}
    .actions {{ display: flex; flex-wrap: wrap; gap: 8px; }}
    .btn {{ display: inline-block; padding: 6px 12px; border: 1px solid #111; color: #111; text-decoration: none; font-size: 0.85rem; }}
    .btn-primary {{ background: #111; color: #fff; }}
    footer {{ margin-top: 32px; font-size: 0.8rem; color: #666; text-align: center; }}
  </style>
</head>
<body>
  <header>
    <h1>闲阅周刊</h1>
    <p class="sub">专为墨水屏与平板阅读优化的开源每周电子杂志 · 同步输出 MD / EPUB 3 / PDF</p>
  </header>
  <div class="opds">
    <strong>KOReader / OPDS 订阅地址：</strong>
    <code>{RAW_BASE}/docs/opds.xml</code>
  </div>
  <main>
{chr(10).join(cards)}
  </main>
  <footer>
    <a href="https://github.com/{REPO_OWNER}/{REPO_NAME}">GitHub 仓库</a> · MIT License
  </footer>
</body>
</html>
"""
    (docs_dir / "index.html").write_text(page, encoding="utf-8")


def main() -> int:
    issues = collect_issues()
    update_readme(issues)
    write_opds(issues)
    write_index_html(issues)
    print(f"✅ 已同步更新目录表与 OPDS 订阅源（共 {len(issues)} 期）：README.md, docs/opds.xml, docs/index.html")
    return 0


if __name__ == "__main__":
    sys.exit(main())
