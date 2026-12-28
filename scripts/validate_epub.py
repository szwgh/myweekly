#!/usr/bin/env python3
"""
Lightweight EPUB 3 integrity validator (pure Python stdlib).
Checks mimetype ordering/compression, container.xml, OPF manifest & spine,
strict XML well-formedness of XHTML files, and internal asset references.
"""

from __future__ import annotations

import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

NS = {
    "container": "urn:oasis:names:tc:opendocument:xmlns:container",
    "opf": "http://www.idpf.org/2007/opf",
    "xhtml": "http://www.w3.org/1999/xhtml",
}


def validate_epub(epub_path: Path) -> list[str]:
    errors: list[str] = []
    if not epub_path.exists():
        return [f"文件不存在: {epub_path}"]

    with zipfile.ZipFile(epub_path, "r") as zf:
        infos = zf.infolist()
        names = set(zf.namelist())
        if not infos or infos[0].filename != "mimetype":
            errors.append("mimetype 必须是 ZIP 的第一个条目")
        else:
            if infos[0].compress_type != zipfile.ZIP_STORED:
                errors.append("mimetype 必须未压缩 (ZIP_STORED)")
            if zf.read("mimetype").decode("ascii", errors="replace") != "application/epub+zip":
                errors.append("mimetype 内容必须是 application/epub+zip")

        if "META-INF/container.xml" not in names:
            return errors + ["缺少 META-INF/container.xml"]

        container = ET.fromstring(zf.read("META-INF/container.xml"))
        rootfile = container.find(".//container:rootfile", NS)
        if rootfile is None or not rootfile.attrib.get("full-path"):
            return errors + ["container.xml 中未找到 rootfile"]

        opf_path = rootfile.attrib["full-path"]
        if opf_path not in names:
            return errors + [f"缺少 OPF 文件: {opf_path}"]

        opf_dir = str(Path(opf_path).parent)
        opf_prefix = "" if opf_dir == "." else f"{opf_dir}/"

        opf = ET.fromstring(zf.read(opf_path))
        manifest: dict[str, tuple[str, str]] = {}
        for item in opf.findall(".//opf:manifest/opf:item", NS):
            iid = item.attrib.get("id", "")
            href = item.attrib.get("href", "")
            mtype = item.attrib.get("media-type", "")
            full_href = f"{opf_prefix}{href}"
            manifest[iid] = (full_href, mtype)
            if full_href not in names:
                errors.append(f"manifest 引用的文件缺失: {full_href}")

        for itemref in opf.findall(".//opf:spine/opf:itemref", NS):
            idref = itemref.attrib.get("idref", "")
            if idref not in manifest:
                errors.append(f"spine 引用了不存在的 manifest id: {idref}")

        # Parse every XHTML file as strict XML & verify local image references
        for iid, (full_href, mtype) in manifest.items():
            if mtype != "application/xhtml+xml" or full_href not in names:
                continue
            try:
                tree = ET.fromstring(zf.read(full_href))
            except ET.ParseError as exc:
                errors.append(f"XHTML XML 解析失败 ({full_href}): {exc}")
                continue
            base_dir = Path(full_href).parent
            for img in tree.findall(".//xhtml:img", NS):
                src = img.attrib.get("src", "")
                if src.startswith(("http://", "https://", "data:")):
                    continue
                target = str((base_dir / src).as_posix())
                if target not in names:
                    errors.append(f"图片引用缺失 ({full_href} -> {target})")

    return errors


def main() -> int:
    if len(sys.argv) < 2:
        print("用法: python3 scripts/validate_epub.py dist/myweekly-xxx.epub")
        return 2
    epub = Path(sys.argv[1])
    errs = validate_epub(epub)
    if errs:
        print(f"❌ 校验失败 ({epub}):")
        for e in errs:
            print(f"  - {e}")
        return 1
    print(f"✅ EPUB 3 校验通过: {epub}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
