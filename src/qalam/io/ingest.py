"""Import chapter source text from local TXT/MD files, EPUBs, or web URLs."""

from __future__ import annotations

import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

import httpx
from bs4 import BeautifulSoup

_DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
    )
}


def _clean_html_to_text(html: str) -> str:
    """Extract readable article paragraphs from HTML (supports WCT, Syosetsu, and EPUB XHTML)."""
    soup = BeautifulSoup(html, "html.parser")

    for tag in soup.select("script, style, nav, footer, header, aside, noscript, form, .comments, #comments"):
        tag.decompose()

    # Prefer known novel content containers (Syosetsu, WordPress/WCT, generic article)
    container = (
        soup.select_one("#novel_honbun")
        or soup.select_one(".p-novel__body")
        or soup.select_one(".entry-content")
        or soup.select_one("article")
        or soup.body
        or soup
    )

    paragraphs: list[str] = []
    for elem in container.find_all(["h1", "h2", "h3", "p"]):
        text = elem.get_text(" ", strip=True)
        text = re.sub(r"\s+", " ", text).strip()
        if text:
            paragraphs.append(text)

    if not paragraphs:
        raw = container.get_text("\n", strip=True)
        paragraphs = [line.strip() for line in raw.splitlines() if line.strip()]

    return "\n\n".join(paragraphs).strip() + "\n"


def load_text_source(source: str, *, timeout: float = 30.0) -> str:
    """Load chapter text from a local file path or an http(s) URL."""
    if source.startswith(("http://", "https://")):
        with httpx.Client(timeout=timeout, headers=_DEFAULT_HEADERS, follow_redirects=True) as client:
            resp = client.get(source)
            resp.raise_for_status()
            return _clean_html_to_text(resp.text)

    path = Path(source)
    if not path.exists():
        raise FileNotFoundError(f"Source file not found: {path}")
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() in {".html", ".xhtml", ".htm"}:
        return _clean_html_to_text(text)
    return text.replace("\r\n", "\n").strip() + "\n"


def list_epub_chapters(epub_path: Path) -> list[dict[str, str | int]]:
    """Return ordered spine items (index, href, title) from an EPUB archive."""
    items: list[dict[str, str | int]] = []
    with zipfile.ZipFile(epub_path, "r") as zf:
        container_xml = zf.read("META-INF/container.xml")
        c_root = ET.fromstring(container_xml)
        rootfile = c_root.find(".//{*}rootfile")
        if rootfile is None:
            raise ValueError("Invalid EPUB: missing rootfile in META-INF/container.xml")
        opf_path = rootfile.attrib["full-path"]
        opf_dir = str(Path(opf_path).parent).replace("\\", "/")
        opf_dir = "" if opf_dir == "." else opf_dir + "/"

        opf_root = ET.fromstring(zf.read(opf_path))
        manifest: dict[str, str] = {}
        for item in opf_root.findall(".//{*}manifest/{*}item"):
            manifest[item.attrib["id"]] = item.attrib["href"]

        for idx, itemref in enumerate(opf_root.findall(".//{*}spine/{*}itemref"), start=1):
            idref = itemref.attrib.get("idref", "")
            href = manifest.get(idref)
            if not href:
                continue
            full_href = f"{opf_dir}{href}"
            title = Path(href).stem
            try:
                raw_html = zf.read(full_href).decode("utf-8", errors="replace")
                soup = BeautifulSoup(raw_html, "html.parser")
                heading = soup.find(["h1", "h2", "title"])
                if heading and heading.get_text(strip=True):
                    title = heading.get_text(" ", strip=True)
            except KeyError:
                pass
            items.append({"index": idx, "href": full_href, "title": title})
    return items


def extract_epub_chapter(epub_path: Path, chapter_index: int) -> tuple[str, str]:
    """Extract (title, clean_text) for a 1-based spine index from an EPUB."""
    spine = list_epub_chapters(epub_path)
    match = next((item for item in spine if item["index"] == chapter_index), None)
    if match is None:
        raise IndexError(f"EPUB chapter index {chapter_index} out of range (1..{len(spine)})")
    with zipfile.ZipFile(epub_path, "r") as zf:
        raw_html = zf.read(str(match["href"])).decode("utf-8", errors="replace")
    return str(match["title"]), _clean_html_to_text(raw_html)
