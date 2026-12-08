"""Watches new_scan_folder for scanned PDFs and splits them at separator sheets.

Drop a PDF in new_scan_folder  ->  pieces appear in split_files as
split_file_1.pdf, split_file_2.pdf, ... and the untouched scan moves to backup_of_scans.

Run:  pythonw splitter.py            (watch forever, no window)
      python  splitter.py --once     (process what is there now, then exit)
"""
import argparse
import logging
import msvcrt
import re
import sys
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

import fitz  # PyMuPDF
import numpy as np
import zxingcpp

SEPARATOR_TEXT = "SCAN-SPLIT-SEPARATOR"
POLL_SECONDS = 3
SETTLE_SECONDS = 6  # a file must sit unchanged this long before we touch it
DATE_FORMAT = "%Y-%m-%d"  # start of each file name, e.g. 2026-12-03 (use "%m-%d-%Y" for 12-03-2026)
EXAMPLE_SHEET ="PRINT_ME_separator_sheet.pdf"

APP_DIR = Path(__file__).resolve().parent
FROZEN = getattr(sys, "frozen", False)  # True when running as the packed SplitScans.exe
log = logging.getLogger("splitter")


def home_folder() -> Path:
    """The folder scans are dropped into: next to the exe, or the parent of _app."""
    return Path(sys.executable).resolve().parent if FROZEN else APP_DIR.parent


def setup_logging(inbox: Path) -> None:
    if FROZEN:  # keep the shared folder tidy: log goes in with the backups
        (inbox / "backup_of_scans").mkdir(exist_ok=True)
        path = inbox / "backup_of_scans" / "split_log.txt"
    else:
        path = APP_DIR / "splitter.log"
    handlers: list[logging.Handler] = [
        RotatingFileHandler(path, maxBytes=500_000, backupCount=2, encoding="utf-8")]
    if sys.stdout:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(message)s", handlers=handlers)


def gray_image(page: fitz.Page, dpi: int) -> np.ndarray:
    pix = page.get_pixmap(dpi=dpi, colorspace=fitz.csGRAY, alpha=False)
    return np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.stride)[:, : pix.width]


def is_separator(page: fitz.Page) -> bool:
    for dpi in (110, 200):  # quick look first, sharper look if nothing found
        for code in zxingcpp.read_barcodes(gray_image(page, dpi)):
            if code.text == SEPARATOR_TEXT:
                return True
    return False


def is_blank(page: fitz.Page) -> bool:
    img = gray_image(page, 50)
    h, w = img.shape
    inner = img[h // 20 : h - h // 20, w // 20 : w - w // 20]  # ignore edge shadows
    return (inner < 160).mean() < 0.001


def analyze(doc: fitz.Document) -> tuple[list[int], set[int]]:
    """Finds separator sheets.

    Returns (pages, cuts): `pages` is every page worth keeping (separator sheets
    removed); `cuts` holds the positions in `pages` where a new document starts.
    """
    pages: list[int] = []
    cuts: set[int] = set()
    after_separator = pending_cut = False
    for i, page in enumerate(doc):
        if is_separator(page):
            after_separator = pending_cut = True
            continue
        if after_separator and is_blank(page):
            after_separator = False  # blank back side of a separator sheet
            continue
        after_separator = False
        if pending_cut and pages:
            cuts.add(len(pages))
        pending_cut = False
        pages.append(i)
    return pages, cuts


def group(pages: list[int], cuts: set[int]) -> list[list[int]]:
    """Turns pages + cut positions into one page list per document."""
    documents: list[list[int]] = []
    for k, page in enumerate(pages):
        if k == 0 or k in cuts:
            documents.append([])
        documents[-1].append(page)
    return documents


def move_page(pages: list[int], cuts: set[int], src: int, dst: int) -> tuple[list[int], set[int]]:
    """Moves pages[src] so it sits before the page now at position dst
    (dst == len(pages) means the end). Returns new (pages, cuts).

    Cuts follow the pages that start files, not fixed positions: the moved page
    joins the file it lands in, and if it was the first page of a file, the page
    after it becomes that file's first page.
    """
    if not 0 <= src < len(pages) or not 0 <= dst <= len(pages) or dst in (src, src + 1):
        return list(pages), set(cuts)
    starters = {pages[k] for k in cuts}
    if src in cuts and src + 1 < len(pages):
        starters.add(pages[src + 1])  # the file it started keeps its boundary
    starters.discard(pages[src])
    new_pages = list(pages)
    moved = new_pages.pop(src)
    new_pages.insert(dst - 1 if dst > src else dst, moved)
    return new_pages, {k for k, p in enumerate(new_pages) if k > 0 and p in starters}


def next_number(out_dir: Path, today: str) -> int:
    """Next number for today's files. Starts at 1 each day, never reuses a number that day."""
    counter_file = out_dir / ".last_number"
    highest = 0
    if counter_file.exists():
        parts = counter_file.read_text().split()
        if len(parts) == 2 and parts[0] == today and parts[1].isdigit():
            highest = int(parts[1])
    for f in out_dir.glob(f"{today}_split_file_*.pdf"):
        m = re.fullmatch(rf"{re.escape(today)}_split_file_(\d+)\.pdf", f.name)
        if m:
            highest = max(highest, int(m.group(1)))
    return highest + 1


def unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    stamp = time.strftime("%Y%m%d_%H%M%S")
    return path.with_name(f"{path.stem}_{stamp}{path.suffix}")


def split_pdf(pdf: Path, out_dir: Path, originals_dir: Path) -> None:
    """Splits at separator sheets only, with no questions asked."""
    with fitz.open(pdf) as doc:
        documents = group(*analyze(doc))
    save_documents(pdf, documents, out_dir, originals_dir)


def save_documents(pdf: Path, documents: list[list[int]], out_dir: Path, originals_dir: Path) -> int:
    """Writes one file per document (a list of page numbers), then backs up the scan.
    Returns how many files were written."""
    with fitz.open(pdf) as doc:
        today = time.strftime(DATE_FORMAT)
        number = next_number(out_dir, today)
        temp_files = []
        try:
            for page_list in documents:
                tmp = out_dir / f"{today}_split_file_{number + len(temp_files)}.part"
                with fitz.open() as piece:
                    for page in page_list:
                        piece.insert_pdf(doc, from_page=page, to_page=page)
                    piece.save(tmp, garbage=3, deflate=True)
                temp_files.append(tmp)
        except Exception:
            for tmp in temp_files:
                tmp.unlink(missing_ok=True)
            raise
        page_count = len(doc)

    for tmp in temp_files:
        tmp.rename(tmp.with_suffix(".pdf"))
    if temp_files:
        (out_dir / ".last_number").write_text(f"{today} {number + len(temp_files) - 1}")
    pdf.rename(unique_path(originals_dir / pdf.name))

    if temp_files:
        log.info("%s (%d pages) -> %s_split_file_%d to %s_split_file_%d",
                 pdf.name, page_count, today, number, today, number + len(temp_files) - 1)
    else:
        log.info("%s had no document pages, nothing written", pdf.name)
    return len(temp_files)


def is_free(pdf: Path) -> bool:
    """False while the scanner (or OneDrive) still has the file open."""
    try:
        with open(pdf, "r+b"):
            return True
    except OSError:
        return False


def waiting_pdfs(inbox: Path) -> list[Path]:
    return sorted(
        (p for p in inbox.iterdir()
         if p.is_file() and p.suffix.lower() == ".pdf" and p.name != EXAMPLE_SHEET),
        key=lambda p: p.stat().st_mtime,
    )


def run(inbox: Path, once: bool) -> None:
    out_dir, originals_dir = inbox / "split_files", inbox / "backup_of_scans"
    out_dir.mkdir(exist_ok=True)
    originals_dir.mkdir(exist_ok=True)
    seen: dict[Path, tuple[tuple[int, float], float]] = {}  # path -> (fingerprint, since)
    failed: dict[Path, tuple[int, float]] = {}
    log.info("Watching %s", inbox)

    while True:
        found = False
        try:
            for pdf in waiting_pdfs(inbox):
                found = True
                st = pdf.stat()
                fingerprint = (st.st_size, st.st_mtime)
                if failed.get(pdf) == fingerprint:
                    continue
                if not once:
                    if seen.get(pdf, (None, 0))[0] != fingerprint:
                        seen[pdf] = (fingerprint, time.time())
                        continue
                    if time.time() - seen[pdf][1] < SETTLE_SECONDS or not is_free(pdf):
                        continue
                try:
                    split_pdf(pdf, out_dir, originals_dir)
                except Exception:
                    log.exception("Could not split %s - left in place", pdf.name)
                    failed[pdf] = fingerprint
                seen.pop(pdf, None)
        except Exception:
            log.exception("Problem while checking the folder")
        if once:
            if not found:
                log.info("No PDFs found to split")
            return
        time.sleep(POLL_SECONDS)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true", help="process current files and exit")
    parser.add_argument("--folder", type=Path, default=home_folder())
    args = parser.parse_args()
    setup_logging(args.folder.resolve())

    lock = None
    if not args.once:  # only one watcher at a time
        lock = open(APP_DIR / "splitter.lock", "w")
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            log.info("Splitter is already running - exiting")
            return

    run(args.folder.resolve(), args.once)


if __name__ == "__main__":
    main()
