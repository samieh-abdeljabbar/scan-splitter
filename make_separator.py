"""Creates separator_sheet.pdf - the page you print and put between documents."""
import io
from pathlib import Path

import fitz  # PyMuPDF
import segno

SEPARATOR_TEXT = "SCAN-SPLIT-SEPARATOR"
OUT = Path(__file__).resolve().parent.parent / "PRINT_ME_separator_sheet.pdf"

W, H = 612, 792  # US Letter, in points (72 per inch)


def qr_png() -> bytes:
    buf = io.BytesIO()
    segno.make(SEPARATOR_TEXT, error="h").save(buf, kind="png", scale=20, border=4)
    return buf.getvalue()


def draw_page(doc: fitz.Document, png: bytes) -> None:
    page = doc.new_page(width=W, height=H)

    def centered(text: str, y: float, size: float) -> None:
        width = fitz.get_text_length(text, fontname="hebo", fontsize=size)
        page.insert_text(((W - width) / 2, y), text, fontname="hebo", fontsize=size)

    centered("SCAN SEPARATOR", 195, 44)
    centered("Place this sheet between documents before scanning.", 228, 14)
    centered("It is removed automatically. Keep it and reuse it.", 248, 14)

    big = 280  # main code, centered
    page.insert_image(fitz.Rect((W - big) / 2, 290, (W + big) / 2, 290 + big), stream=png)

    small, m = 100, 30  # backup codes in the corners
    for x, y in ((m, m), (W - m - small, m), (m, H - m - small), (W - m - small, H - m - small)):
        page.insert_image(fitz.Rect(x, y, x + small, y + small), stream=png)


def write_sheet(path: Path) -> None:
    png = qr_png()
    doc = fitz.open()
    draw_page(doc, png)
    draw_page(doc, png)  # second side, for double-sided printing
    doc.save(path)
    doc.close()


def main() -> None:
    write_sheet(OUT)
    print(f"Wrote {OUT}")


if __name__ == "__main__":
    main()
