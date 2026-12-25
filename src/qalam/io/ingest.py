"""Import chapter source text from local TXT/MD/PDF files, EPUBs, or web URLs."""

from __future__ import annotations

import re
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

import httpx
from bs4 import BeautifulSoup
from pypdf import PdfReader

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
                heading = soup.find("h1") or soup.find("h2") or soup.find("title")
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


_PDF_HEADING_RE = re.compile(
    r"^(?:Arc\s+\d+\s*[,\-–—:]\s*)?"
    r"(?:Chapter\s+\d+|Prologue|Epilogue|Interlude(?:\s+\d+)?|Side\s+Story)"
    r"(?:\s*[–—:\-–]\s*.+)?$",
    re.IGNORECASE,
)


def _flatten_pdf_outline(
    reader: PdfReader,
    items: list[Any],
    out: list[tuple[str, int]],
) -> None:
    """Recursively flatten PDF bookmark outline into (title, 1-based page) pairs."""
    for item in items:
        if isinstance(item, list):
            _flatten_pdf_outline(reader, item, out)
            continue
        try:
            title = str(getattr(item, "title", "") or "").strip()
            page_idx = reader.get_destination_page_number(item)
            if title and page_idx is not None:
                out.append((title, page_idx + 1))
        except (AttributeError, TypeError, ValueError):
            pass


def list_pdf_chapters(pdf_path: Path) -> list[dict[str, str | int]]:
    """Return ordered chapters (index, title, start_page, end_page) from a PDF.

    Uses PDF bookmarks (outline) when available; otherwise scans page openings
    for common chapter heading patterns.
    """
    reader = PdfReader(str(pdf_path))
    total_pages = len(reader.pages)
    if total_pages == 0:
        return []

    raw_entries: list[tuple[str, int]] = []
    try:
        outline = getattr(reader, "outline", None) or []
        if outline:
            _flatten_pdf_outline(reader, outline, raw_entries)
    except Exception:
        raw_entries = []

    # Filter out duplicates on the same page with identical titles and sort by page
    deduped: list[tuple[str, int]] = []
    seen: set[tuple[str, int]] = set()
    for title, page in sorted(raw_entries, key=lambda x: x[1]):
        if (title, page) not in seen and 1 <= page <= total_pages:
            seen.add((title, page))
            deduped.append((title, page))

    # Fallback: scan lines at top of pages for chapter heading patterns
    if len(deduped) < 2:
        scanned: list[tuple[str, int]] = []
        for p_idx, page in enumerate(reader.pages, start=1):
            text = page.extract_text() or ""
            for line in text.splitlines()[:8]:
                s = line.strip()
                if 3 <= len(s) <= 100 and _PDF_HEADING_RE.match(s):
                    scanned.append((s, p_idx))
                    break
        if scanned:
            deduped = scanned

    if not deduped:
        return [
            {
                "index": 1,
                "title": pdf_path.stem,
                "start_page": 1,
                "end_page": total_pages,
            }
        ]

    chapters: list[dict[str, str | int]] = []
    for idx, (title, start_page) in enumerate(deduped, start=1):
        if idx < len(deduped):
            next_start = deduped[idx][1]
            end_page = max(start_page, next_start - 1)
        else:
            end_page = total_pages
        chapters.append(
            {
                "index": idx,
                "title": title,
                "start_page": start_page,
                "end_page": end_page,
            }
        )
    return chapters


def _clean_pdf_pages_to_text(page_texts: list[str]) -> str:
    """Strip page numbers and repeated running headers/footers, then reflow paragraphs."""
    # Detect repeated top/bottom lines across pages (running headers/footers)
    edge_counts: Counter[str] = Counter()
    split_pages: list[list[str]] = []
    for raw in page_texts:
        lines = [ln.strip() for ln in raw.replace("\r\n", "\n").splitlines()]
        non_empty = [ln for ln in lines if ln]
        if non_empty:
            edge_counts[non_empty[0]] += 1
            if len(non_empty) > 1:
                edge_counts[non_empty[-1]] += 1
        split_pages.append(lines)

    repeat_threshold = max(3, int(len(page_texts) * 0.4))
    repeated = {
        ln for ln, count in edge_counts.items() if count >= repeat_threshold and len(ln) <= 80
    }

    paragraphs: list[str] = []
    current_lines: list[str] = []

    def _flush() -> None:
        if current_lines:
            joined = " ".join(current_lines)
            joined = re.sub(r"\s+", " ", joined).strip()
            if joined:
                paragraphs.append(joined)
            current_lines.clear()

    for lines in split_pages:
        for ln in lines:
            if not ln:
                _flush()
                continue
            # Drop isolated page numbers or repeated headers/footers
            if re.fullmatch(r"\d{1,5}", ln) or ln in repeated:
                continue
            # Fix hyphenated line-wrap breaks (e.g. "some- thing" handled on join)
            if current_lines and current_lines[-1].endswith("-") and ln[0:1].islower():
                current_lines[-1] = current_lines[-1][:-1] + ln
                continue
            # Start a new paragraph on dialogue quote or scene break markers
            is_dialogue_start = ln.startswith(('"', "“", "「", "『", "—", "――"))
            is_scene_break = bool(re.fullmatch(r"[△▼▲▽★☆◆◇•*~\-–—\s]{2,}", ln))
            if is_scene_break:
                _flush()
                paragraphs.append(ln)
                continue
            if current_lines and (
                is_dialogue_start
                or current_lines[-1].endswith((".", "!", "?", '"', "”", "」", "…"))
                and len(current_lines[-1]) < 65
            ):
                _flush()
            current_lines.append(ln)
        _flush()

    return "\n\n".join(paragraphs).strip() + "\n"


def extract_pdf_chapter(pdf_path: Path, chapter_index: int) -> tuple[str, str]:
    """Extract (title, clean_text) for a 1-based chapter index from a PDF."""
    chapters = list_pdf_chapters(pdf_path)
    match = next((item for item in chapters if item["index"] == chapter_index), None)
    if match is None:
        raise IndexError(f"PDF chapter index {chapter_index} out of range (1..{len(chapters)})")

    reader = PdfReader(str(pdf_path))
    start_p = int(match["start_page"]) - 1
    end_p = int(match["end_page"])
    page_texts = [reader.pages[i].extract_text() or "" for i in range(start_p, end_p)]
    return str(match["title"]), _clean_pdf_pages_to_text(page_texts)
