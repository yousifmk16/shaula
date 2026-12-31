"""Zero-dependency `.docx` RTL and XLIFF 1.2 round-trip I/O for Shoula.

Uses Python standard library `zipfile` and `xml.etree.ElementTree` only — no
C-extension or optional `python-docx` dependency required.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_W = f"{{{_W_NS}}}"
_XLIFF_NS = "urn:oasis:names:tc:xliff:document:1.2"

ET.register_namespace("w", _W_NS)

_CONTENT_TYPES_XML = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/word/document.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
    "</Types>"
)

_RELS_XML = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
    'Target="word/document.xml"/>'
    "</Relationships>"
)


def _paragraph_text(p_elem: ET.Element) -> str:
    return "".join(t.text or "" for t in p_elem.iter(f"{_W}t"))


def _ensure_bidi_on_paragraph(p_elem: ET.Element) -> None:
    p_pr = p_elem.find(f"{_W}pPr")
    if p_pr is None:
        p_pr = ET.Element(f"{_W}pPr")
        p_elem.insert(0, p_pr)
    if p_pr.find(f"{_W}bidi") is None:
        ET.SubElement(p_pr, f"{_W}bidi")


def _set_paragraph_rtl_text(p_elem: ET.Element, text: str) -> None:
    _ensure_bidi_on_paragraph(p_elem)
    # Remove existing runs so paragraph text replaces cleanly without orphaned fragments
    for child in list(p_elem):
        if child.tag == f"{_W}r":
            p_elem.remove(child)
    run = ET.SubElement(p_elem, f"{_W}r")
    r_pr = ET.SubElement(run, f"{_W}rPr")
    ET.SubElement(r_pr, f"{_W}rtl")
    t_elem = ET.SubElement(run, f"{_W}t")
    t_elem.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    t_elem.text = text


def create_minimal_docx(paragraphs: list[str], out_docx: Path) -> Path:
    """Create a minimal valid `.docx` containing the given paragraphs."""
    doc = ET.Element(f"{_W}document")
    body = ET.SubElement(doc, f"{_W}body")
    for para in paragraphs:
        p_elem = ET.SubElement(body, f"{_W}p")
        run = ET.SubElement(p_elem, f"{_W}r")
        t_elem = ET.SubElement(run, f"{_W}t")
        t_elem.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        t_elem.text = para
    xml_bytes = ET.tostring(doc, encoding="utf-8", xml_declaration=True)
    out_docx.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_docx, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", _CONTENT_TYPES_XML.encode("utf-8"))
        zf.writestr("_rels/.rels", _RELS_XML.encode("utf-8"))
        zf.writestr("word/document.xml", xml_bytes)
    return out_docx


def parse_docx_units(docx_path: Path) -> list[str]:
    """Extract non-empty paragraph strings from a `.docx` file's `word/document.xml`."""
    if not docx_path.exists():
        raise FileNotFoundError(f"DOCX file not found: {docx_path}")
    with zipfile.ZipFile(docx_path, "r") as zf:
        xml_bytes = zf.read("word/document.xml")
    root = ET.fromstring(xml_bytes)
    units: list[str] = []
    for p_elem in root.iter(f"{_W}p"):
        text = _paragraph_text(p_elem).strip()
        if text:
            units.append(text)
    return units


def reassemble_docx(
    src_docx: Path,
    translated_paragraphs: list[str],
    out_docx: Path,
) -> Path:
    """Write a copy of `src_docx` with non-empty paragraphs replaced and marked RTL (`bidi`/`rtl`)."""
    if not src_docx.exists():
        raise FileNotFoundError(f"Source DOCX file not found: {src_docx}")
    out_docx.parent.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(src_docx, "r") as zin:
        doc_xml = zin.read("word/document.xml")
        root = ET.fromstring(doc_xml)
        idx = 0
        for p_elem in root.iter(f"{_W}p"):
            if not _paragraph_text(p_elem).strip():
                continue
            if idx < len(translated_paragraphs):
                _set_paragraph_rtl_text(p_elem, translated_paragraphs[idx])
                idx += 1
        new_doc_xml = ET.tostring(root, encoding="utf-8", xml_declaration=True)

        with zipfile.ZipFile(out_docx, "w", compression=zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                if item.filename == "word/document.xml":
                    zout.writestr(item, new_doc_xml)
                else:
                    zout.writestr(item, zin.read(item.filename))
    return out_docx


def export_xliff(
    units: list[dict[str, str]],
    out_path: Path,
    *,
    source_lang: str = "en",
    target_lang: str = "ar",
    original: str = "chapter",
) -> Path:
    """Export aligned `[{id, source, target}]` units to standard XLIFF 1.2 XML."""
    xliff = ET.Element("xliff", {"version": "1.2", "xmlns": _XLIFF_NS})
    file_el = ET.SubElement(
        xliff,
        "file",
        {
            "original": original,
            "source-language": source_lang,
            "target-language": target_lang,
            "datatype": "plaintext",
        },
    )
    body = ET.SubElement(file_el, "body")
    for idx, unit in enumerate(units, start=1):
        uid = str(unit.get("id") or f"u{idx:04d}")
        tu = ET.SubElement(body, "trans-unit", {"id": uid})
        src = ET.SubElement(tu, "source")
        src.text = str(unit.get("source", ""))
        tgt = ET.SubElement(tu, "target")
        tgt.text = str(unit.get("target", ""))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    xml_bytes = ET.tostring(xliff, encoding="utf-8", xml_declaration=True)
    out_path.write_bytes(xml_bytes)
    return out_path


def import_xliff(xliff_path: Path) -> list[dict[str, str]]:
    """Parse XLIFF 1.2 XML back into aligned `[{id, source, target}]` dicts."""
    if not xliff_path.exists():
        raise FileNotFoundError(f"XLIFF file not found: {xliff_path}")
    root = ET.fromstring(xliff_path.read_bytes())
    units: list[dict[str, str]] = []
    for elem in root.iter():
        tag_local = elem.tag.rsplit("}", 1)[-1]
        if tag_local != "trans-unit":
            continue
        uid = elem.attrib.get("id", "")
        source_text = ""
        target_text = ""
        for child in elem:
            c_local = child.tag.rsplit("}", 1)[-1]
            if c_local == "source":
                source_text = "".join(child.itertext())
            elif c_local == "target":
                target_text = "".join(child.itertext())
        units.append({"id": uid, "source": source_text, "target": target_text})
    return units
