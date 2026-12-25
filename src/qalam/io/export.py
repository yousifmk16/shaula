"""Export translated Arabic chapters to Markdown, standalone RTL HTML, and RTL EPUB 3."""

from __future__ import annotations

import html
import json
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from qalam.pipeline.engine import TranslationPipeline


def _collect_chapters(pipeline: TranslationPipeline) -> list[dict[str, str]]:
    """Gather all translated chapters (preferring final.md, falling back to draft.md)."""
    chapters: list[dict[str, str]] = []
    for cid in pipeline.list_chapters():
        cdir = pipeline.chapter_dir(cid)
        target = cdir / "final.md"
        if not target.exists():
            target = cdir / "draft.md"
        if not target.exists():
            continue
        title = cid
        analysis_path = cdir / "analysis.json"
        if analysis_path.exists():
            try:
                data = json.loads(analysis_path.read_text(encoding="utf-8"))
                title = data.get("chapter_title_ar") or cid
            except (json.JSONDecodeError, OSError):
                pass
        chapters.append(
            {
                "id": cid,
                "title": title,
                "text": target.read_text(encoding="utf-8").strip(),
            }
        )
    return chapters


def _paragraphs_to_html(text: str) -> str:
    parts = [p.strip() for p in text.split("\n\n") if p.strip()]
    return "\n".join(f"<p>{html.escape(p)}</p>" for p in parts)


def export_markdown(pipeline: TranslationPipeline, output_path: Path) -> Path:
    config = pipeline.load_config()
    chapters = _collect_chapters(pipeline)
    if not chapters:
        raise ValueError(f"No translated chapters found in project {pipeline.slug!r}.")

    book_title = config.title_ar or config.title
    sections = [f"# {book_title}\n"]
    if config.author:
        sections.append(f"**المؤلف:** {config.author}\n")
    for ch in chapters:
        sections.append(f"\n---\n\n## {ch['title']}\n\n{ch['text']}\n")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("\n".join(sections).strip() + "\n", encoding="utf-8")
    return output_path


def export_html(pipeline: TranslationPipeline, output_path: Path) -> Path:
    config = pipeline.load_config()
    chapters = _collect_chapters(pipeline)
    if not chapters:
        raise ValueError(f"No translated chapters found in project {pipeline.slug!r}.")

    book_title = html.escape(config.title_ar or config.title)
    toc_items = "\n".join(
        f'<li><a href="#{html.escape(ch["id"])}">{html.escape(ch["title"])}</a></li>'
        for ch in chapters
    )
    body_sections = "\n".join(
        f'<section id="{html.escape(ch["id"])}">\n'
        f'<h2>{html.escape(ch["title"])}</h2>\n'
        f'{_paragraphs_to_html(ch["text"])}\n'
        f'</section>'
        for ch in chapters
    )

    doc = f"""<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{book_title}</title>
  <style>
    :root {{
      color-scheme: dark;
      --bg: #08090a;
      --surface: #0f1011;
      --text: #f7f8f8;
      --muted: #9297a1;
      --border: rgba(255,255,255,0.09);
      --accent: #5e6ad2;
    }}
    body {{
      margin: 0;
      padding: 40px 24px;
      background: var(--bg);
      color: var(--text);
      font-family: "Amiri", "IBM Plex Sans Arabic", "Segoe UI", Tahoma, sans-serif;
      font-size: 1.2rem;
      line-height: 2.05;
    }}
    main {{
      max-width: 720px;
      margin: 0 auto;
    }}
    header {{
      border-bottom: 1px solid var(--border);
      padding-bottom: 24px;
      margin-bottom: 32px;
    }}
    h1 {{
      font-size: 2rem;
      margin: 0 0 8px 0;
    }}
    nav.toc {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 16px 24px;
      margin-bottom: 40px;
    }}
    nav.toc a {{
      color: var(--accent);
      text-decoration: none;
    }}
    section {{
      padding-bottom: 32px;
      margin-bottom: 32px;
      border-bottom: 1px solid var(--border);
    }}
    h2 {{
      font-size: 1.5rem;
      margin: 0 0 20px 0;
    }}
    p {{
      margin: 0 0 18px 0;
      text-align: justify;
    }}
  </style>
</head>
<body>
  <main>
    <header>
      <h1>{book_title}</h1>
      <p style="color: var(--muted);">{html.escape(config.author)}</p>
    </header>
    <nav class="toc">
      <strong>الفهرس</strong>
      <ol>{toc_items}</ol>
    </nav>
    {body_sections}
  </main>
</body>
</html>
"""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(doc, encoding="utf-8")
    return output_path


def export_epub(pipeline: TranslationPipeline, output_path: Path) -> Path:
    """Build a valid RTL EPUB 3 archive using only the Python standard library."""
    config = pipeline.load_config()
    chapters = _collect_chapters(pipeline)
    if not chapters:
        raise ValueError(f"No translated chapters found in project {pipeline.slug!r}.")

    book_title = config.title_ar or config.title
    book_id = f"urn:uuid:{uuid.uuid4()}"
    modified = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    css = (
        'body { direction: rtl; text-align: right; font-family: "Amiri", "Traditional Arabic", serif; '
        "line-height: 1.9; margin: 1.2em; }\n"
        "h1, h2 { text-align: right; margin-bottom: 0.8em; }\n"
        "p { margin: 0 0 0.9em 0; text-align: justify; }\n"
    )

    container_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">\n'
        "  <rootfiles>\n"
        '    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>\n'
        "  </rootfiles>\n"
        "</container>\n"
    )

    manifest_items = [
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
        '<item id="css" href="styles.css" media-type="text/css"/>',
    ]
    spine_items: list[str] = []
    nav_links: list[str] = []
    chapter_files: list[tuple[str, str]] = []

    for idx, ch in enumerate(chapters, start=1):
        fname = f"chapter_{idx:03d}.xhtml"
        item_id = f"ch{idx:03d}"
        manifest_items.append(
            f'<item id="{item_id}" href="{fname}" media-type="application/xhtml+xml"/>'
        )
        spine_items.append(f'<itemref idref="{item_id}"/>')
        nav_links.append(f'<li><a href="{fname}">{html.escape(ch["title"])}</a></li>')
        xhtml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<!DOCTYPE html>\n'
            '<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="ar" lang="ar" dir="rtl">\n'
            "<head>\n"
            f"  <title>{html.escape(ch['title'])}</title>\n"
            '  <link rel="stylesheet" type="text/css" href="styles.css"/>\n'
            "</head>\n"
            "<body>\n"
            f"  <h2>{html.escape(ch['title'])}</h2>\n"
            f"  {_paragraphs_to_html(ch['text'])}\n"
            "</body>\n"
            "</html>\n"
        )
        chapter_files.append((f"OEBPS/{fname}", xhtml))

    nav_xhtml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE html>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" '
        'xml:lang="ar" lang="ar" dir="rtl">\n'
        "<head>\n"
        f"  <title>{html.escape(book_title)}</title>\n"
        '  <link rel="stylesheet" type="text/css" href="styles.css"/>\n'
        "</head>\n"
        "<body>\n"
        '  <nav epub:type="toc" id="toc">\n'
        "    <h1>الفهرس</h1>\n"
        f"    <ol>{''.join(nav_links)}</ol>\n"
        "  </nav>\n"
        "</body>\n"
        "</html>\n"
    )

    content_opf = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid">\n'
        '  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
        f'    <dc:identifier id="bookid">{book_id}</dc:identifier>\n'
        f"    <dc:title>{html.escape(book_title)}</dc:title>\n"
        "    <dc:language>ar</dc:language>\n"
        f"    <dc:creator>{html.escape(config.author or 'Qalam')}</dc:creator>\n"
        f'    <meta property="dcterms:modified">{modified}</meta>\n'
        "  </metadata>\n"
        "  <manifest>\n    "
        + "\n    ".join(manifest_items)
        + "\n  </manifest>\n"
        '  <spine page-progression-direction="rtl">\n    '
        + "\n    ".join(spine_items)
        + "\n  </spine>\n"
        "</package>\n"
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output_path, "w") as zf:
        # Per EPUB 3 spec, mimetype must be first and uncompressed
        zf.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        zf.writestr("META-INF/container.xml", container_xml)
        zf.writestr("OEBPS/content.opf", content_opf)
        zf.writestr("OEBPS/nav.xhtml", nav_xhtml)
        zf.writestr("OEBPS/styles.css", css)
        for path_in_zip, data in chapter_files:
            zf.writestr(path_in_zip, data)
    return output_path
