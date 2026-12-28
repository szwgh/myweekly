#!/usr/bin/env python3
"""
MyWeekly All-in-One Issue Builder (MD + EPUB 3 + PDF)

用法:
    python3 scripts/build_issue.py md/2026-W53
    python3 scripts/build_issue.py md/2026-W53/issue.md

输出目录（根目录 3 个文件夹）:
    md/<YYYY-Www>/                    # Markdown 源稿与配图（图文混排，方便存档/开源）
    epub/myweekly-<YYYY-Www>.epub     # 标准 EPUB 3（10 寸墨水屏 / KOReader 专版）
    pdf/myweekly-<YYYY-Www>.pdf       # 158x210mm 杂志 PDF（headless Chrome 渲染）
"""

from __future__ import annotations

import argparse
import base64
import datetime
import mimetypes
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Optional

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_epub  # noqa: E402
import validate_epub  # noqa: E402


def find_chrome() -> Optional[str]:
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            return found
    return None


def data_uri(raw: bytes, mime: str) -> str:
    b64 = base64.b64encode(raw).decode("ascii")
    return f"data:{mime};base64,{b64}"


def build_pdf(md_path: Path, pdf_path: Path) -> Path:
    chrome = find_chrome()
    if not chrome:
        raise RuntimeError("未找到 google-chrome / chromium，无法渲染 PDF。")

    global_cfg = build_epub.load_config(ROOT_DIR / "config.yaml")
    eink_cfg = global_cfg.get("eink", {})
    if not isinstance(eink_cfg, dict):
        eink_cfg = {}

    doc = build_epub.parse_issue(md_path, global_cfg)
    lang = str(doc.meta.get("language", "zh-CN"))
    title = str(doc.meta.get("title", "闲阅周刊"))
    subtitle = str(doc.meta.get("subtitle", ""))
    issue_num = doc.meta.get("issue", 1)
    try:
        issue_tag = f"No.{int(issue_num):03d}"
    except Exception:
        issue_tag = f"No.{issue_num}"
    date_str = str(doc.meta.get("date", datetime.date.today().isoformat()))
    period_str = str(doc.meta.get("period", ""))
    full_title = f"{title} {issue_tag}"
    if period_str:
        full_title = f"{title} {issue_tag} ({period_str})"

    css_path = ROOT_DIR / "templates" / "pdf.css"
    css_text = css_path.read_text(encoding="utf-8") if css_path.exists() else ""

    def resolve_image_data_uri(src: str) -> Optional[str]:
        if src.startswith(("http://", "https://", "data:")):
            return src
        cand = (doc.base_dir / src).resolve()
        if not cand.exists():
            return None
        raw, mime, _ = build_epub.optimize_image_bytes(cand, eink_cfg)
        return data_uri(raw, mime)

    # Cover image
    cover_uri: Optional[str] = None
    for cand_name in ("cover.png", "cover.jpg", "cover.jpeg", "images/cover.png", "images/cover.jpg"):
        cp = doc.base_dir / cand_name
        if cp.exists():
            raw, mime, _ = build_epub.optimize_image_bytes(cp, eink_cfg)
            cover_uri = data_uri(raw, mime)
            break
    if cover_uri is None:
        cb = build_epub.generate_cover_png(doc, eink_cfg)
        if cb:
            cover_uri = data_uri(cb, "image/png")

    cover_html = ""
    if cover_uri:
        cover_html = f'<div class="pdf-cover-page"><img src="{cover_uri}" alt="{build_epub.xml_escape(full_title)}" /></div>'

    # Front Clickable Directory (immediately after cover -> tap to jump, then flip page by page!)
    import re as _re
    sub_heading_re = _re.compile(r"^###\s+(.+?)\s*\{#([A-Za-z0-9_-]+)\}\s*$")
    toc_parts = ['<ul class="toc-list">']
    for sec in doc.sections:
        sec_first_href = f"#{sec.articles[0].slug}" if sec.articles else "#"
        toc_parts.append(
            f'<li class="toc-section"><a href="{sec_first_href}">{build_epub.xml_escape(sec.title)}</a>'
            + (f'<span class="toc-sec-desc"> — {build_epub.xml_escape(sec.desc)}</span>' if sec.desc else "")
            + "</li>"
        )
        for art in sec.articles:
            toc_parts.append(
                f'<li class="toc-item"><a href="#{art.slug}">{build_epub.xml_escape(art.title)}</a></li>'
            )
            for ln in art.body_md.splitlines():
                m_sub = sub_heading_re.match(ln.strip())
                if m_sub and not m_sub.group(2).endswith("-list"):
                    toc_parts.append(
                        f'<li class="toc-subitem"><a href="#{build_epub.xml_escape(m_sub.group(2))}">'
                        f'{build_epub.xml_escape(m_sub.group(1).strip())}</a></li>'
                    )
    toc_parts.append("</ul>")

    editorial_html = build_epub.md_to_xhtml(doc.editorial_md, resolve_image_data_uri) if doc.editorial_md else ""
    editorial_block = f'<div class="editorial-note"><h2>编者按</h2>\n{editorial_html}</div>' if editorial_html else ""

    masthead_html = f"""
<div class="pdf-page-break" id="front-toc">
  <div class="masthead masthead-compact">
    <p class="masthead-issue">{build_epub.xml_escape(title)} · {build_epub.xml_escape(issue_tag)}{(' · ' + build_epub.xml_escape(period_str)) if period_str else ''} · 出版 {build_epub.xml_escape(date_str)}</p>
    <h1 class="masthead-title">本期总目录</h1>
    <p class="masthead-subtitle">点击任意栏目或标题直达阅读，之后顺序翻页即可</p>
  </div>
  {''.join(toc_parts)}
  {editorial_block}
</div>
"""

    sections_html = []
    for sec_idx, sec in enumerate(doc.sections):
        desc_html = f'<p class="section-desc">{build_epub.xml_escape(sec.desc)}</p>' if sec.desc else ""
        banner = (
            '<div class="section-banner">'
            '<p class="section-label">'
            f'<span>{build_epub.xml_escape(sec.sec_id.upper())}</span>'
            ' · <a class="back-to-toc" href="#front-toc">← 返回目录</a>'
            '</p>'
            f'<h1 class="section-title">{build_epub.xml_escape(sec.title)}</h1>'
            f"{desc_html}"
            "</div>"
        )
        arts_html = []
        for art_idx, art in enumerate(sec.articles):
            top_nav = '<p class="article-nav-top"><a class="back-to-toc" href="#front-toc">← 返回目录</a></p>' if art_idx > 0 else ""
            meta_html = f'<p class="article-meta">{build_epub.xml_escape(art.meta)}</p>' if art.meta else ""
            body_html = build_epub.md_to_xhtml(art.body_md, resolve_image_data_uri)
            src_html = ""
            if art.sources:
                items = "<br />".join(build_epub.render_inline(s, resolve_image_data_uri) for s in art.sources)
                src_html = f'<div class="source-box"><strong>参考与原文：</strong><br />{items}</div>'
            arts_html.append(
                f'<article class="pdf-article" id="{art.slug}">'
                f"{top_nav}"
                f'<h1 class="article-title">{build_epub.xml_escape(art.title)}</h1>'
                f"{meta_html}{body_html}{src_html}"
                "</article>"
            )
        cls = "pdf-page-break" if sec_idx < len(doc.sections) - 1 else ""
        sections_html.append(f'<section class="{cls}">{banner}{"".join(arts_html)}</section>')

    full_html = f"""<!DOCTYPE html>
<html lang="{build_epub.xml_escape(lang)}">
<head>
  <meta charset="UTF-8" />
  <title>{build_epub.xml_escape(full_title)}</title>
  <style>
{css_text}
  </style>
</head>
<body>
{cover_html}
{masthead_html}
{''.join(sections_html)}
</body>
</html>
"""

    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", suffix=".html", encoding="utf-8", delete=False) as tf:
        tf.write(full_html)
        tmp_html = Path(tf.name)

    try:
        cmd = [
            chrome,
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--no-pdf-header-footer",
            f"--print-to-pdf={pdf_path.resolve()}",
            tmp_html.as_uri(),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if res.returncode != 0 or not pdf_path.exists():
            raise RuntimeError(f"Chrome 渲染 PDF 失败:\n{res.stderr}")
    finally:
        tmp_html.unlink(missing_ok=True)

    return pdf_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Build MD + EPUB 3 + PDF weekly magazine issue.")
    parser.add_argument("input", help="Path to issue directory (e.g. md/2026-W53) or issue.md")
    parser.add_argument("--no-pdf", action="store_true", help="Skip PDF generation")
    parser.add_argument("--no-epub", action="store_true", help="Skip EPUB generation")
    args = parser.parse_args()

    inp = Path(args.input)
    md_path = inp / "issue.md" if inp.is_dir() else inp
    if not md_path.exists():
        print(f"❌ 找不到期号文件: {md_path}", file=sys.stderr)
        return 1

    slug = md_path.parent.name if md_path.name == "issue.md" else md_path.stem
    print(f"📄 [MD]   源稿就绪: {md_path}")

    if not args.no_epub:
        epub_out = ROOT_DIR / "epub" / f"myweekly-{slug}.epub"
        build_epub.build_epub(md_path, epub_out)
        errs = validate_epub.validate_epub(epub_out)
        if errs:
            print(f"❌ [EPUB] 校验失败: {errs}", file=sys.stderr)
            return 1
        print(f"✅ [EPUB] 已生成并校验通过: {epub_out} ({epub_out.stat().st_size / 1024:.1f} KB)")

    if not args.no_pdf:
        pdf_out = ROOT_DIR / "pdf" / f"myweekly-{slug}.pdf"
        build_pdf(md_path, pdf_out)
        print(f"✅ [PDF]  已生成: {pdf_out} ({pdf_out.stat().st_size / 1024:.1f} KB)")

    import update_catalog  # noqa: E402
    update_catalog.main()

    return 0


if __name__ == "__main__":
    sys.exit(main())
