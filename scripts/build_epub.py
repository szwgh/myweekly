#!/usr/bin/env python3
"""
MyWeekly EPUB 3 Builder
零重型依赖（仅需 Python 3 标准库；Pillow/PyYAML 可选）将 Markdown 周刊编译为
针对墨水屏与平板阅读优化的标准 EPUB 3 电子杂志。

用法:
    python3 scripts/build_epub.py issues/2026-W53
    python3 scripts/build_epub.py issues/2026-W53/issue.md -o dist/myweekly-001.epub
"""

from __future__ import annotations

import argparse
import datetime
import html
import mimetypes
import os
import re
import sys
import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

try:
    import yaml  # type: ignore
except ImportError:
    yaml = None

try:
    from PIL import Image, ImageDraw, ImageFont  # type: ignore
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

ROOT_DIR = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class Article:
    slug: str
    title: str
    meta: str = ""
    body_md: str = ""
    sources: List[str] = field(default_factory=list)


@dataclass
class Section:
    sec_id: str
    title: str
    desc: str = ""
    articles: List[Article] = field(default_factory=list)


@dataclass
class IssueDoc:
    meta: Dict[str, object]
    editorial_md: str
    sections: List[Section]
    base_dir: Path


# ---------------------------------------------------------------------------
# Simple YAML / Frontmatter parser (uses PyYAML when available)
# ---------------------------------------------------------------------------

def parse_yaml_text(text: str) -> Dict[str, object]:
    if yaml is not None:
        data = yaml.safe_load(text)
        return data if isinstance(data, dict) else {}

    # Minimal fallback parser for simple key: value and list items
    result: Dict[str, object] = {}
    current_list_key: Optional[str] = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("- ") and current_list_key:
            val = line[2:].strip().strip('"').strip("'")
            lst = result.setdefault(current_list_key, [])
            if isinstance(lst, list):
                lst.append(val)
            continue
        if ":" in line:
            k, v = line.split(":", 1)
            key = k.strip()
            val = v.strip()
            if not val:
                result[key] = []
                current_list_key = key
            else:
                current_list_key = None
                val_clean = val.strip('"').strip("'")
                if val_clean.isdigit():
                    result[key] = int(val_clean)
                elif val_clean.lower() in ("true", "false"):
                    result[key] = val_clean.lower() == "true"
                else:
                    result[key] = val_clean
    return result


def split_frontmatter(md_text: str) -> Tuple[Dict[str, object], str]:
    text = md_text.replace("\r\n", "\n")
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end != -1:
            fm = parse_yaml_text(text[4:end])
            body = text[end + 5:].lstrip("\n")
            return fm, body
    return {}, text


def load_config(config_path: Path) -> Dict[str, object]:
    if config_path.exists():
        return parse_yaml_text(config_path.read_text(encoding="utf-8"))
    return {}


# ---------------------------------------------------------------------------
# Issue parser (# 卷首语 / # [section:id] 栏目名 / ## 文章标题)
# ---------------------------------------------------------------------------

SECTION_RE = re.compile(r"^#\s+\[section:([^\]]+)\]\s*(.+?)\s*$")
H1_RE = re.compile(r"^#\s+(.+?)\s*$")
H2_RE = re.compile(r"^##\s+(.+?)\s*$")
SOURCE_QUOTE_RE = re.compile(r"^>\s*(原文链接|来源链接|延伸阅读|参考链接)\s*[：:]\s*(.+?)\s*$")
META_QUOTE_RE = re.compile(r"^>\s*(来源|作者|日期|阅读)[：:]\s*.+$")


def parse_issue(md_path: Path, global_cfg: Dict[str, object]) -> IssueDoc:
    raw = md_path.read_text(encoding="utf-8")
    fm, body = split_frontmatter(raw)

    meta: Dict[str, object] = {
        "title": global_cfg.get("title", "闲阅周刊"),
        "subtitle": global_cfg.get("subtitle", "每周精选资讯与深度观察"),
        "author": global_cfg.get("author", "MyWeekly"),
        "publisher": global_cfg.get("publisher", "MyWeekly Open Press"),
        "language": global_cfg.get("language", "zh-CN"),
        "issue": 1,
        "date": datetime.date.today().isoformat(),
        "period": "",
        "editor": global_cfg.get("author", "MyWeekly"),
        "highlights": [],
    }
    meta.update(fm)

    editorial_lines: List[str] = []
    sections: List[Section] = []
    current_section: Optional[Section] = None
    current_article_lines: List[str] = []
    current_article_title: Optional[str] = None
    in_editorial = False
    in_code_fence = False
    article_counter = 0

    def flush_article() -> None:
        nonlocal current_article_title, current_article_lines, article_counter
        if current_section is None or current_article_title is None:
            current_article_lines = []
            current_article_title = None
            return
        article_counter += 1
        meta_line = ""
        sources: List[str] = []
        cleaned_lines: List[str] = []

        # Strip trailing horizontal rules used as visual separators
        lines = list(current_article_lines)
        while lines and (not lines[-1].strip() or lines[-1].strip() == "---"):
            lines.pop()

        for idx, ln in enumerate(lines):
            stripped = ln.strip()
            if not meta_line and idx <= 2 and META_QUOTE_RE.match(stripped) and not SOURCE_QUOTE_RE.match(stripped):
                meta_line = stripped.lstrip(">").strip()
                continue
            m_src = SOURCE_QUOTE_RE.match(stripped)
            if m_src:
                sources.append(f"{m_src.group(1)}：{m_src.group(2)}")
                continue
            cleaned_lines.append(ln)

        current_section.articles.append(
            Article(
                slug=f"art-{article_counter:03d}",
                title=current_article_title,
                meta=meta_line,
                body_md="\n".join(cleaned_lines).strip(),
                sources=sources,
            )
        )
        current_article_title = None
        current_article_lines = []

    for line in body.splitlines():
        if line.strip().startswith("```"):
            in_code_fence = not in_code_fence

        if not in_code_fence:
            m_sec = SECTION_RE.match(line)
            if m_sec:
                flush_article()
                in_editorial = False
                sec_id = m_sec.group(1).strip()
                sec_title = m_sec.group(2).strip()
                current_section = Section(sec_id=sec_id, title=sec_title)
                sections.append(current_section)
                continue

            m_h1 = H1_RE.match(line)
            if m_h1 and not m_h1.group(1).startswith("[section:"):
                h1_text = m_h1.group(1).strip()
                if h1_text in ("卷首语", "编者按", "本期导读", "Editorial"):
                    flush_article()
                    in_editorial = True
                    current_section = None
                    continue
                else:
                    flush_article()
                    in_editorial = False
                    sec_id = f"sec-{len(sections) + 1}"
                    current_section = Section(sec_id=sec_id, title=h1_text)
                    sections.append(current_section)
                    continue

            if current_section is not None:
                m_h2 = H2_RE.match(line)
                if m_h2:
                    flush_article()
                    current_article_title = m_h2.group(1).strip()
                    current_article_lines = []
                    continue
                if current_article_title is None and line.strip().startswith(">") and not current_section.desc:
                    current_section.desc = line.strip().lstrip(">").strip()
                    continue

        if in_editorial:
            editorial_lines.append(line)
        elif current_section is not None and current_article_title is not None:
            current_article_lines.append(line)

    flush_article()

    # Clean trailing --- from editorial
    while editorial_lines and (not editorial_lines[-1].strip() or editorial_lines[-1].strip() == "---"):
        editorial_lines.pop()

    return IssueDoc(
        meta=meta,
        editorial_md="\n".join(editorial_lines).strip(),
        sections=sections,
        base_dir=md_path.parent,
    )


# ---------------------------------------------------------------------------
# Built-in Markdown -> XHTML5 converter (strictly XML-well-formed!)
# ---------------------------------------------------------------------------

def xml_escape(text: str) -> str:
    return html.escape(text, quote=True)


def render_inline(text: str, image_resolver=None) -> str:
    """Convert inline Markdown syntax to strict XHTML5."""
    # Protect inline code first
    placeholders: List[str] = []

    def stash(html_frag: str) -> str:
        token = f"\x00PH{len(placeholders)}\x00"
        placeholders.append(html_frag)
        return token

    # Inline code
    text = re.sub(
        r"`([^`]+)`",
        lambda m: stash(f"<code>{xml_escape(m.group(1))}</code>"),
        text,
    )

    # Images ![alt](src)
    def repl_img(m: re.Match) -> str:
        alt = m.group(1).strip()
        src = m.group(2).strip()
        if image_resolver is not None:
            resolved = image_resolver(src)
            if resolved is None:
                return stash(f'<span class="missing-img">[图片: {xml_escape(alt or src)}]</span>')
            src = resolved
        return stash(f'<img src="{xml_escape(src)}" alt="{xml_escape(alt)}" />')

    text = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", repl_img, text)

    # Links [label](url)
    def repl_link(m: re.Match) -> str:
        label = xml_escape(m.group(1).strip())
        url = xml_escape(m.group(2).strip())
        return stash(f'<a href="{url}">{label}</a>')

    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", repl_link, text)

    # Escape remaining text
    text = xml_escape(text)

    # Bold / Italic / Strikethrough
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"__([^_]+)__", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", text)
    text = re.sub(r"~~([^~]+)~~", r"<del>\1</del>", text)

    # Bare URLs
    text = re.sub(
        r"(?<!href=&quot;)(https?://[^\s<>&]+)",
        r'<a href="\1">\1</a>',
        text,
    )

    # Restore placeholders
    for idx, frag in enumerate(placeholders):
        text = text.replace(f"\x00PH{idx}\x00", frag)

    return text


def md_to_xhtml(md_text: str, image_resolver=None) -> str:
    """Convert block Markdown to strict XHTML5 body fragments."""
    if not md_text.strip():
        return ""

    lines = md_text.replace("\r\n", "\n").splitlines()
    out: List[str] = []
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]
        stripped = line.strip()

        if not stripped:
            i += 1
            continue

        # HTML comment skip
        if stripped.startswith("<!--"):
            while i < n and "-->" not in lines[i]:
                i += 1
            i += 1
            continue

        # Bilingual collapsible block: :::orig [label] ... :::
        if stripped.startswith(":::orig"):
            summary_label = stripped[len(":::orig"):].strip() or "查看英文原文 / Original English"
            i += 1
            inner_lines: List[str] = []
            while i < n and lines[i].strip() != ":::":
                inner_lines.append(lines[i])
                i += 1
            i += 1  # consume closing :::
            inner_html = md_to_xhtml("\n".join(inner_lines), image_resolver)
            out.append(
                '<details class="bilingual-orig">'
                f'<summary>{xml_escape(summary_label)}</summary>'
                f'<div class="bilingual-orig-body">{inner_html}</div>'
                '</details>'
            )
            continue

        # Fenced code block
        if stripped.startswith("```"):
            i += 1
            code_lines: List[str] = []
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            i += 1  # consume closing fence
            out.append(f"<pre><code>{xml_escape(chr(10).join(code_lines))}</code></pre>")
            continue

        # Horizontal rule
        if re.match(r"^([-*_])\1{2,}$", stripped):
            out.append("<hr />")
            i += 1
            continue

        # Headings (shifted cleanly inside article: ## -> h2, ### -> h2, #### -> h3)
        # Supports optional {#anchor-id} for clickable in-page jumps (e.g. Top 10 list -> detail)
        m_h = re.match(r"^(#{1,6})\s+(.+?)\s*$", stripped)
        if m_h:
            level = len(m_h.group(1))
            tag = "h2" if level <= 3 else "h3"
            heading_text = m_h.group(2).strip()
            id_attr = ""
            m_id = re.match(r"^(.+?)\s*\{#([A-Za-z0-9_-]+)\}\s*$", heading_text)
            if m_id:
                heading_text = m_id.group(1).strip()
                id_attr = f' id="{xml_escape(m_id.group(2))}"'
            out.append(f"<{tag}{id_attr}>{render_inline(heading_text, image_resolver)}</{tag}>")
            i += 1
            continue

        # Standalone image paragraph -> <figure>
        m_img = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)\s*$", stripped)
        if m_img:
            alt = m_img.group(1).strip()
            src = m_img.group(2).strip()
            resolved = image_resolver(src) if image_resolver else src
            if resolved:
                cap = f"<figcaption>{xml_escape(alt)}</figcaption>" if alt else ""
                out.append(
                    f'<figure><img src="{xml_escape(resolved)}" alt="{xml_escape(alt)}" />{cap}</figure>'
                )
            else:
                out.append(f'<p class="missing-img">[图片: {xml_escape(alt or src)}]</p>')
            i += 1
            continue

        # Blockquote
        if stripped.startswith(">"):
            q_lines: List[str] = []
            while i < n and lines[i].strip().startswith(">"):
                q_lines.append(re.sub(r"^>\s?", "", lines[i].strip()))
                i += 1
            inner = md_to_xhtml("\n".join(q_lines), image_resolver)
            out.append(f"<blockquote>{inner}</blockquote>")
            continue

        # Pipe table
        if "|" in stripped and i + 1 < n and re.match(r"^\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?$", lines[i + 1].strip()):
            header_cells = [c.strip() for c in stripped.strip("|").split("|")]
            i += 2  # skip header + separator
            rows: List[List[str]] = []
            while i < n and "|" in lines[i].strip() and lines[i].strip():
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            thead = "<thead><tr>" + "".join(f"<th>{render_inline(c, image_resolver)}</th>" for c in header_cells) + "</tr></thead>"
            tbody_rows = []
            for r in rows:
                tbody_rows.append("<tr>" + "".join(f"<td>{render_inline(c, image_resolver)}</td>" for c in r) + "</tr>")
            tbody = "<tbody>" + "".join(tbody_rows) + "</tbody>"
            out.append(f"<table>{thead}{tbody}</table>")
            continue

        # Unordered list
        if re.match(r"^[-*+]\s+", stripped):
            items: List[str] = []
            while i < n and re.match(r"^\s*[-*+]\s+", lines[i]):
                item_text = re.sub(r"^\s*[-*+]\s+", "", lines[i]).strip()
                # Support checkbox syntax
                if item_text.startswith("[ ] "):
                    item_text = "☐ " + item_text[4:]
                elif item_text.startswith(("[x] ", "[X] ")):
                    item_text = "☑ " + item_text[4:]
                items.append(f"<li>{render_inline(item_text, image_resolver)}</li>")
                i += 1
            out.append("<ul>" + "".join(items) + "</ul>")
            continue

        # Ordered list
        if re.match(r"^\d+\.\s+", stripped):
            items = []
            while i < n and re.match(r"^\s*\d+\.\s+", lines[i]):
                item_text = re.sub(r"^\s*\d+\.\s+", "", lines[i]).strip()
                items.append(f"<li>{render_inline(item_text, image_resolver)}</li>")
                i += 1
            out.append("<ol>" + "".join(items) + "</ol>")
            continue

        # Regular paragraph
        para_lines: List[str] = []
        while i < n:
            cur = lines[i].strip()
            if (
                not cur
                or cur.startswith(("#", ">", "```", "<!--"))
                or re.match(r"^([-*_])\1{2,}$", cur)
                or re.match(r"^[-*+]\s+", cur)
                or re.match(r"^\d+\.\s+", cur)
                or re.match(r"^!\[[^\]]*\]\([^)]+\)\s*$", cur)
            ):
                break
            para_lines.append(cur)
            i += 1
        out.append(f"<p>{render_inline(' '.join(para_lines), image_resolver)}</p>")

    return "\n".join(out)


# ---------------------------------------------------------------------------
# E-ink Cover Generator (Pillow, Noto CJK SC auto-detection)
# ---------------------------------------------------------------------------

def _find_cjk_font(prefer_serif: bool = True, bold: bool = False) -> Tuple[Optional[str], int]:
    """Locate Simplified Chinese font path and TTC index."""
    candidates: List[str] = []
    if prefer_serif:
        candidates += [
            "/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc" if bold else "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc",
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc" if bold else "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        ]
    else:
        candidates += [
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc" if bold else "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc" if bold else "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc",
        ]
    candidates += [
        "/usr/share/fonts/truetype/arphic/uming.ttc",
        "/usr/share/fonts/truetype/arphic/ukai.ttc",
        "/System/Library/Fonts/PingFang.ttc",
        "C:/Windows/Fonts/msyh.ttc",
    ]

    for path in candidates:
        if not os.path.exists(path):
            continue
        if path.lower().endswith(".ttc") and HAS_PIL:
            for idx in range(10):
                try:
                    f = ImageFont.truetype(path, 32, index=idx)
                    name = " ".join(f.getname())
                    if "SC" in name or "CN" in name:
                        return path, idx
                except Exception:
                    break
            return path, 0
        return path, 0
    return None, 0


def _wrap_text(draw, text: str, font, max_width: int) -> List[str]:
    tokens = re.findall(r"[A-Za-z0-9_.\-+/:]+|\s+|.", text)
    lines: List[str] = []
    current = ""
    for tok in tokens:
        test = current + tok
        bbox = draw.textbbox((0, 0), test, font=font)
        if bbox[2] - bbox[0] <= max_width or not current:
            current = test
        else:
            lines.append(current.rstrip())
            current = tok.lstrip()
    if current.strip():
        lines.append(current.rstrip())
    return lines


def generate_cover_png(doc: IssueDoc, eink_cfg: Dict[str, object]) -> Optional[bytes]:
    if not HAS_PIL:
        return None

    w = int(eink_cfg.get("cover_width", 1404))
    h = int(eink_cfg.get("cover_height", 1872))
    img = Image.new("RGB", (w, h), (255, 255, 255))
    draw = ImageDraw.Draw(img)

    serif_bold_p, serif_bold_i = _find_cjk_font(prefer_serif=True, bold=True)
    serif_reg_p, serif_reg_i = _find_cjk_font(prefer_serif=True, bold=False)
    sans_reg_p, sans_reg_i = _find_cjk_font(prefer_serif=False, bold=False)
    sans_bold_p, sans_bold_i = _find_cjk_font(prefer_serif=False, bold=True)

    def load_font(path: Optional[str], idx: int, size: int):
        if path:
            try:
                return ImageFont.truetype(path, size, index=idx)
            except Exception:
                pass
        return ImageFont.load_default()

    f_issue = load_font(sans_bold_p, sans_bold_i, 36)
    f_title = load_font(serif_bold_p, serif_bold_i, 152)
    f_subtitle = load_font(serif_reg_p, serif_reg_i, 46)
    f_label = load_font(sans_bold_p, sans_bold_i, 30)
    f_item = load_font(sans_reg_p, sans_reg_i, 38)
    f_foot = load_font(sans_reg_p, sans_reg_i, 30)

    margin = 110
    content_w = w - margin * 2

    # Crisp editorial frame lines
    draw.rectangle([margin - 32, margin - 32, w - margin + 32, h - margin + 32], outline=(0, 0, 0), width=4)
    draw.line([(margin, 210), (w - margin, 210)], fill=(0, 0, 0), width=8)

    issue_num = doc.meta.get("issue", 1)
    try:
        issue_str = f"NO. {int(issue_num):03d}"
    except Exception:
        issue_str = f"NO. {issue_num}"
    date_str = str(doc.meta.get("date", ""))
    period_str = str(doc.meta.get("period", ""))

    # Top metadata bar
    draw.text((margin, 155), issue_str, fill=(0, 0, 0), font=f_issue)
    right_text = period_str or date_str
    rb = draw.textbbox((0, 0), right_text, font=f_issue)
    draw.text((w - margin - (rb[2] - rb[0]), 155), right_text, fill=(60, 60, 60), font=f_issue)

    # Magazine Masthead Title
    title = str(doc.meta.get("title", "闲阅周刊"))
    y = 320
    for ln in _wrap_text(draw, title, f_title, content_w):
        tb = draw.textbbox((0, 0), ln, font=f_title)
        draw.text((margin, y), ln, fill=(0, 0, 0), font=f_title)
        y += (tb[3] - tb[1]) + 34

    subtitle = str(doc.meta.get("subtitle", ""))
    if subtitle:
        y += 20
        for ln in _wrap_text(draw, subtitle, f_subtitle, content_w):
            tb = draw.textbbox((0, 0), ln, font=f_subtitle)
            draw.text((margin, y), ln, fill=(60, 60, 60), font=f_subtitle)
            y += (tb[3] - tb[1]) + 18

    # Bold graphic divider block (classic print magazine look on e-ink)
    y = max(y + 70, 740)
    draw.line([(margin, y), (w - margin, y)], fill=(0, 0, 0), width=3)
    badge_text = "本期精选"
    bb = draw.textbbox((0, 0), badge_text, font=f_label)
    bw, bh = bb[2] - bb[0], bb[3] - bb[1]
    box_w, box_h = bw + 48, 52
    box_y = y + 24
    draw.rectangle([margin, box_y, margin + box_w, box_y + box_h], fill=(0, 0, 0))
    draw.text((margin + (box_w - bw) // 2 - bb[0], box_y + (box_h - bh) // 2 - bb[1]), badge_text, fill=(255, 255, 255), font=f_label)
    y += 120

    # Highlights (from frontmatter or first article titles)
    highlights = doc.meta.get("highlights", [])
    if not isinstance(highlights, list) or not highlights:
        highlights = [a.title for s in doc.sections for a in s.articles][:4]

    for idx, item in enumerate(highlights[:5], start=1):
        num_label = f"0{idx}"
        draw.text((margin, y + 4), num_label, fill=(100, 100, 100), font=f_issue)
        wrapped = _wrap_text(draw, str(item), f_item, content_w - 110)
        for wln in wrapped:
            draw.text((margin + 96, y), wln, fill=(20, 20, 20), font=f_item)
            y += 58
        y += 26
        if y > h - 300:
            break

    # Subtle geometric accent bar above footer
    draw.line([(margin, h - 220), (w - margin, h - 220)], fill=(0, 0, 0), width=2)
    editor = str(doc.meta.get("editor", doc.meta.get("author", "MyWeekly")))
    foot_left = f"{editor}  ·  EPUB 3  ·  墨水屏专版"
    draw.text((margin, h - 185), foot_left, fill=(70, 70, 70), font=f_foot)
    fb = draw.textbbox((0, 0), date_str, font=f_foot)
    draw.text((w - margin - (fb[2] - fb[0]), h - 185), date_str, fill=(70, 70, 70), font=f_foot)

    import io
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def optimize_image_bytes(path: Path, eink_cfg: Dict[str, object]) -> Tuple[bytes, str, str]:
    """Read and optionally resize/grayscale an image for e-ink screens."""
    ext = path.suffix.lower()
    raw = path.read_bytes()
    if not HAS_PIL or ext == ".svg":
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        return raw, mime, path.suffix.lower()

    max_w = int(eink_cfg.get("image_max_width", 1200))
    to_gray = bool(eink_cfg.get("grayscale_images", False))
    quality = int(eink_cfg.get("jpeg_quality", 85))

    try:
        import io
        with Image.open(path) as im:
            changed = False
            if to_gray and im.mode not in ("L", "1"):
                im = im.convert("L")
                changed = True
            if im.width > max_w:
                new_h = int(im.height * (max_w / im.width))
                im = im.resize((max_w, new_h), Image.Resampling.LANCZOS)
                changed = True
            if not changed:
                mime = mimetypes.guess_type(path.name)[0] or "image/png"
                return raw, mime, ext

            buf = io.BytesIO()
            if ext in (".jpg", ".jpeg"):
                if im.mode in ("RGBA", "P"):
                    im = im.convert("RGB")
                im.save(buf, format="JPEG", quality=quality, optimize=True)
                return buf.getvalue(), "image/jpeg", ".jpg"
            im.save(buf, format="PNG", optimize=True)
            return buf.getvalue(), "image/png", ".png"
    except Exception:
        mime = mimetypes.guess_type(path.name)[0] or "image/png"
        return raw, mime, ext


# ---------------------------------------------------------------------------
# XHTML page wrapper
# ---------------------------------------------------------------------------

def wrap_xhtml(title: str, lang: str, body_html: str, css_href: str = "style.css") -> str:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="{xml_escape(lang)}" lang="{xml_escape(lang)}">
<head>
  <meta charset="UTF-8" />
  <title>{xml_escape(title)}</title>
  <link rel="stylesheet" type="text/css" href="{xml_escape(css_href)}" />
</head>
<body>
{body_html}
</body>
</html>
"""


# ---------------------------------------------------------------------------
# EPUB 3 packager
# ---------------------------------------------------------------------------

def build_epub(input_path: Path, output_path: Optional[Path] = None) -> Path:
    md_path = input_path / "issue.md" if input_path.is_dir() else input_path
    if not md_path.exists():
        raise FileNotFoundError(f"找不到期号 Markdown 文件: {md_path}")

    global_cfg = load_config(ROOT_DIR / "config.yaml")
    eink_cfg = global_cfg.get("eink", {})
    if not isinstance(eink_cfg, dict):
        eink_cfg = {}

    doc = parse_issue(md_path, global_cfg)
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

    if output_path is None:
        slug = md_path.parent.name if md_path.name == "issue.md" else md_path.stem
        out_dir = ROOT_DIR / "epub"
        out_dir.mkdir(parents=True, exist_ok=True)
        output_path = out_dir / f"myweekly-{slug}.epub"
    else:
        output_path.parent.mkdir(parents=True, exist_ok=True)

    css_path = ROOT_DIR / "templates" / "epub.css"
    css_text = css_path.read_text(encoding="utf-8") if css_path.exists() else ""

    # Track embedded images so each is bundled once
    images_manifest: List[Tuple[str, str, str, bytes]] = []  # (id, href, mime, bytes)
    image_map: Dict[str, str] = {}

    def resolve_image(src: str) -> Optional[str]:
        if src.startswith(("http://", "https://")):
            return src
        if src in image_map:
            return image_map[src]
        candidate = (doc.base_dir / src).resolve()
        if not candidate.exists():
            return None
        data, mime, new_ext = optimize_image_bytes(candidate, eink_cfg)
        img_id = f"img-{len(images_manifest) + 1:03d}"
        href = f"images/{img_id}{new_ext}"
        images_manifest.append((img_id, href, mime, data))
        image_map[src] = href
        return href

    # Cover image: prefer existing images/cover.png or cover.jpg, else generate
    cover_bytes: Optional[bytes] = None
    cover_mime = "image/png"
    cover_href = "images/cover.png"
    for cand_name in ("cover.png", "cover.jpg", "cover.jpeg", "images/cover.png", "images/cover.jpg"):
        cp = doc.base_dir / cand_name
        if cp.exists():
            cover_bytes, cover_mime, ext = optimize_image_bytes(cp, eink_cfg)
            cover_href = f"images/cover{ext}"
            break
    if cover_bytes is None:
        cover_bytes = generate_cover_png(doc, eink_cfg)

    # Prepare XHTML pages
    pages: List[Tuple[str, str, str, str]] = []  # (id, href, title, xhtml)
    nav_entries: List[Tuple[str, str, List[Tuple[str, str]]]] = []  # (title, href, children)

    # 1. Cover page
    if cover_bytes is not None:
        cover_body = (
            '<div style="text-align:center; margin:0; padding:0;">'
            f'<img src="{cover_href}" alt="{xml_escape(full_title)}" style="max-width:100%; max-height:100%; border:none;" />'
            "</div>"
        )
        pages.append(("cover", "cover.xhtml", "封面", wrap_xhtml("封面", lang, cover_body)))

    # 2. Front Clickable Directory (immediately after cover -> tap to jump, then flip page by page!)
    sub_heading_re = re.compile(r"^###\s+(.+?)\s*\{#([A-Za-z0-9_-]+)\}\s*$")
    toc_html_parts = ['<ul class="toc-list">']
    for sec in doc.sections:
        sec_first_href = f"{sec.articles[0].slug}.xhtml" if sec.articles else "#"
        toc_html_parts.append(
            f'<li class="toc-section"><a href="{sec_first_href}">{xml_escape(sec.title)}</a>'
            + (f'<span class="toc-sec-desc"> — {xml_escape(sec.desc)}</span>' if sec.desc else "")
            + "</li>"
        )
        for art in sec.articles:
            toc_html_parts.append(
                f'<li class="toc-item"><a href="{art.slug}.xhtml">{xml_escape(art.title)}</a></li>'
            )
            # Automatically expose clickable sub-items (e.g. Top 10 headlines) directly in the front directory
            for ln in art.body_md.splitlines():
                m_sub = sub_heading_re.match(ln.strip())
                if m_sub and not m_sub.group(2).endswith("-list"):
                    toc_html_parts.append(
                        f'<li class="toc-subitem"><a href="{art.slug}.xhtml#{xml_escape(m_sub.group(2))}">'
                        f'{xml_escape(m_sub.group(1).strip())}</a></li>'
                    )
    toc_html_parts.append("</ul>")

    editorial_html = md_to_xhtml(doc.editorial_md, resolve_image) if doc.editorial_md else ""
    editorial_block = f'<div class="editorial-note"><h2>编者按</h2>\n{editorial_html}</div>' if editorial_html else ""

    masthead_body = f"""
<div class="masthead masthead-compact">
  <p class="masthead-issue">{xml_escape(title)} · {xml_escape(issue_tag)}{(' · ' + xml_escape(period_str)) if period_str else ''} · 出版 {xml_escape(date_str)}</p>
  <h1 class="masthead-title">本期总目录</h1>
  <p class="masthead-subtitle">点击任意栏目或标题直达阅读，之后顺序翻页即可</p>
</div>
{''.join(toc_html_parts)}
{editorial_block}
"""
    pages.append(("masthead", "masthead.xhtml", "本期总目录", wrap_xhtml("本期总目录", lang, masthead_body)))
    nav_entries.append(("本期总目录", "masthead.xhtml", []))

    # 3. Sections & Articles
    for sec in doc.sections:
        sec_children: List[Tuple[str, str]] = []
        for idx, art in enumerate(sec.articles):
            banner = ""
            if idx == 0:
                desc_html = f'<p class="section-desc">{xml_escape(sec.desc)}</p>' if sec.desc else ""
                banner = (
                    '<div class="section-banner">'
                    '<p class="section-label">'
                    f'<span>{xml_escape(sec.sec_id.upper())}</span>'
                    ' · <a class="back-to-toc" href="masthead.xhtml">← 返回目录</a>'
                    '</p>'
                    f'<h1 class="section-title">{xml_escape(sec.title)}</h1>'
                    f"{desc_html}"
                    "</div>\n"
                )
            else:
                banner = '<p class="article-nav-top"><a class="back-to-toc" href="masthead.xhtml">← 返回目录</a></p>\n'
            meta_html = f'<p class="article-meta">{xml_escape(art.meta)}</p>' if art.meta else ""
            body_html = md_to_xhtml(art.body_md, resolve_image)
            src_html = ""
            if art.sources:
                items = "<br />".join(render_inline(s, resolve_image) for s in art.sources)
                src_html = f'<div class="source-box"><strong>参考与原文：</strong><br />{items}</div>'

            page_body = (
                f"{banner}"
                f'<h1 class="article-title">{xml_escape(art.title)}</h1>\n'
                f"{meta_html}\n"
                f"{body_html}\n"
                f"{src_html}"
            )
            href = f"{art.slug}.xhtml"
            pages.append((art.slug, href, art.title, wrap_xhtml(art.title, lang, page_body)))
            sec_children.append((art.title, href))

        if sec_children:
            nav_entries.append((sec.title, sec_children[0][1], sec_children))


    # Build EPUB 3 nav.xhtml
    nav_li_parts = []
    for entry_title, entry_href, children in nav_entries:
        if children:
            sub = "\n".join(f'          <li><a href="{ch}">{xml_escape(ct)}</a></li>' for ct, ch in children)
            nav_li_parts.append(
                f'        <li><a href="{entry_href}">{xml_escape(entry_title)}</a>\n'
                f'          <ol>\n{sub}\n          </ol>\n'
                f'        </li>'
            )
        else:
            nav_li_parts.append(f'        <li><a href="{entry_href}">{xml_escape(entry_title)}</a></li>')

    nav_xhtml = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="{xml_escape(lang)}" lang="{xml_escape(lang)}">
<head>
  <meta charset="UTF-8" />
  <title>目录</title>
  <link rel="stylesheet" type="text/css" href="style.css" />
</head>
<body>
  <nav epub:type="toc" id="toc">
    <h1>目录</h1>
    <ol>
{chr(10).join(nav_li_parts)}
    </ol>
  </nav>
</body>
</html>
"""

    # Build EPUB 2 toc.ncx for universal compatibility
    book_id = f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_DNS, f'myweekly-{full_title}-{date_str}')}"
    play_order = 1
    ncx_points = []
    for entry_title, entry_href, children in nav_entries:
        pid = f"nav-{play_order}"
        cur_order = play_order
        play_order += 1
        sub_points = []
        for ct, ch in children:
            sub_points.append(
                f"""      <navPoint id="nav-{play_order}" playOrder="{play_order}">
        <navLabel><text>{xml_escape(ct)}</text></navLabel>
        <content src="{ch}"/>
      </navPoint>"""
            )
            play_order += 1
        sub_block = ("\n" + "\n".join(sub_points) + "\n") if sub_points else ""
        ncx_points.append(
            f"""    <navPoint id="{pid}" playOrder="{cur_order}">
      <navLabel><text>{xml_escape(entry_title)}</text></navLabel>
      <content src="{entry_href}"/>{sub_block}    </navPoint>"""
        )

    toc_ncx = f"""<?xml version="1.0" encoding="UTF-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">
  <head>
    <meta name="dtb:uid" content="{book_id}"/>
    <meta name="dtb:depth" content="2"/>
    <meta name="dtb:totalPageCount" content="0"/>
    <meta name="dtb:maxPageNumber" content="0"/>
  </head>
  <docTitle><text>{xml_escape(full_title)}</text></docTitle>
  <navMap>
{chr(10).join(ncx_points)}
  </navMap>
</ncx>
"""

    # Build content.opf
    modified = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    manifest_items = [
        '    <item id="style" href="style.css" media-type="text/css"/>',
        '    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
        '    <item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
    ]
    if cover_bytes is not None:
        manifest_items.append(
            f'    <item id="cover-image" href="{cover_href}" media-type="{cover_mime}" properties="cover-image"/>'
        )
    for img_id, img_href, img_mime, _ in images_manifest:
        manifest_items.append(f'    <item id="{img_id}" href="{img_href}" media-type="{img_mime}"/>')
    for page_id, page_href, _, _ in pages:
        manifest_items.append(f'    <item id="{page_id}" href="{page_href}" media-type="application/xhtml+xml"/>')

    spine_items = [f'    <itemref idref="{page_id}"/>' for page_id, _, _, _ in pages]

    content_opf = f"""<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:identifier id="bookid">{book_id}</dc:identifier>
    <dc:title>{xml_escape(full_title)}</dc:title>
    <dc:language>{xml_escape(lang)}</dc:language>
    <dc:creator>{xml_escape(str(doc.meta.get('author', 'MyWeekly')))}</dc:creator>
    <dc:publisher>{xml_escape(str(doc.meta.get('publisher', 'MyWeekly Open Press')))}</dc:publisher>
    <dc:date>{xml_escape(date_str)}</dc:date>
    <meta property="dcterms:modified">{modified}</meta>
    {'<meta name="cover" content="cover-image"/>' if cover_bytes is not None else ''}
  </metadata>
  <manifest>
{chr(10).join(manifest_items)}
  </manifest>
  <spine toc="ncx">
{chr(10).join(spine_items)}
  </spine>
</package>
"""

    container_xml = """<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>
"""

    # Write ZIP archive following strict EPUB 3 spec (mimetype first, uncompressed)
    with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        zf.writestr("META-INF/container.xml", container_xml.encode("utf-8"))
        zf.writestr("OEBPS/content.opf", content_opf.encode("utf-8"))
        zf.writestr("OEBPS/nav.xhtml", nav_xhtml.encode("utf-8"))
        zf.writestr("OEBPS/toc.ncx", toc_ncx.encode("utf-8"))
        zf.writestr("OEBPS/style.css", css_text.encode("utf-8"))
        if cover_bytes is not None:
            zf.writestr(f"OEBPS/{cover_href}", cover_bytes)
        for _, img_href, _, img_data in images_manifest:
            zf.writestr(f"OEBPS/{img_href}", img_data)
        for _, page_href, _, page_xhtml in pages:
            zf.writestr(f"OEBPS/{page_href}", page_xhtml.encode("utf-8"))

    return output_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Build an e-ink optimized EPUB 3 weekly magazine from Markdown.")
    parser.add_argument("input", help="Path to issue directory (e.g. issues/2026-W53) or issue.md")
    parser.add_argument("-o", "--output", help="Output .epub path (default: dist/myweekly-<slug>.epub)")
    args = parser.parse_args()

    out = build_epub(Path(args.input), Path(args.output) if args.output else None)
    size_kb = out.stat().st_size / 1024
    print(f"✅ 已生成 EPUB 3 电子杂志: {out} ({size_kb:.1f} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
