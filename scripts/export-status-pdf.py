import re
import sys
import textwrap
from pathlib import Path


def clean_text(s: str) -> str:
    replacements = {
        "\u2014": "-",
        "\u2013": "-",
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2022": "-",
        "\u2192": "->",
        "\u00a0": " ",
    }
    for k, v in replacements.items():
        s = s.replace(k, v)
    s = re.sub(r"`([^`]+)`", r"\1", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"\1", s)
    s = re.sub(r"\*([^*]+)\*", r"\1", s)
    return s.encode("latin-1", "replace").decode("latin-1")


def pdf_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def build_pdf_bytes(md_text: str) -> bytes:
    # Layout A4: 595 x 842 pt
    page_w, page_h = 595, 842
    margin_x, margin_top, margin_bottom = 48, 52, 52
    usable_h = page_h - margin_top - margin_bottom

    # Prepare styled lines: (font_key, font_size, leading, indent_x, text)
    items: list[tuple[str, int, int, int, str]] = []
    for raw in md_text.splitlines():
        line = raw.rstrip()
        if not line.strip():
            items.append(("F1", 10, 8, 0, ""))
            continue
        if line.strip() == "---":
            items.append(("F1", 9, 12, 0, "-" * 86))
            continue

        m = re.match(r"^(#{1,3})\s+(.*)$", line)
        if m:
            lvl = len(m.group(1))
            txt = clean_text(m.group(2))
            if lvl == 1:
                items.append(("F2", 15, 22, 0, txt))
            elif lvl == 2:
                items.append(("F1", 10, 6, 0, ""))
                items.append(("F2", 12, 18, 0, txt))
            else:
                items.append(("F2", 10, 15, 0, txt))
            continue

        m_li = re.match(r"^(\s*)[-*]\s+(.*)$", line)
        if m_li:
            indent = 14 if len(m_li.group(1)) >= 2 else 6
            txt = clean_text(m_li.group(2))
            wrapped = textwrap.wrap(txt, width=max(55, 84 - indent // 4)) or [""]
            for idx, wline in enumerate(wrapped):
                prefix = "- " if idx == 0 else "  "
                items.append(("F1", 9.5, 13, indent, prefix + wline))
            continue

        txt = clean_text(line)
        for wline in textwrap.wrap(txt, width=86) or [""]:
            items.append(("F1", 9.5, 13, 0, wline))

    # Paginate
    pages: list[list[str]] = []
    cur_cmds: list[str] = []
    y = page_h - margin_top

    for font, size, leading, indent_x, txt in items:
        if y - leading < margin_bottom:
            pages.append(cur_cmds)
            cur_cmds = []
            y = page_h - margin_top
        if txt:
            x = margin_x + indent_x
            cur_cmds.append(f"BT /{font} {size} Tf 1 0 0 1 {x} {y} Tm ({pdf_escape(txt)}) Tj ET")
        y -= leading

    if cur_cmds or not pages:
        pages.append(cur_cmds)

    # Assemble PDF objects
    objects: list[bytes] = []

    def add_obj(data: bytes) -> int:
        objects.append(data)
        return len(objects)

    # 1: Catalog, 2: Pages, 3: Font Regular, 4: Font Bold
    add_obj(b"<< /Type /Catalog /Pages 2 0 R >>")
    add_obj(b"PLACEHOLDER_PAGES")
    add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")

    page_ids: list[int] = []
    for p_idx, cmds in enumerate(pages, start=1):
        footer = f"BT /F1 8 Tf 1 0 0 1 {margin_x} 26 Tm (Muse Creative Lab - STATUS-PROJECT | Halaman {p_idx}/{len(pages)}) Tj ET"
        stream_str = "\n".join(cmds + [footer])
        stream_bytes = stream_str.encode("latin-1")
        content_id = add_obj(
            f"<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii") + stream_bytes + b"\nendstream"
        )
        page_id = add_obj(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {page_w} {page_h}] "
            f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents {content_id} 0 R >>".encode("ascii")
        )
        page_ids.append(page_id)

    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("ascii")

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for idx, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{idx} 0 obj\n".encode("ascii"))
        out.extend(obj)
        out.extend(b"\nendobj\n")

    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)


def main() -> None:
    if len(sys.argv) < 3:
        print("Usage: export-status-pdf.py <input.md> <output.pdf>")
        sys.exit(1)

    md_path = Path(sys.argv[1]).resolve()
    pdf_path = Path(sys.argv[2]).resolve()
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    pdf_bytes = build_pdf_bytes(md_path.read_text(encoding="utf-8"))
    pdf_path.write_bytes(pdf_bytes)
    print(f"OK: {pdf_path} ({len(pdf_bytes)} bytes)")


if __name__ == "__main__":
    main()
