"""Review screen: shows every page of a scan and lets you click where to cut.

For each PDF waiting in new_scan_folder a full-screen window opens with page
thumbnails on the left and a large, zoomable preview of the selected page on
the right. Click the line between two pages to start a new file there, then
press Split. Printed separator sheets are found automatically and their cuts
are pre-marked.
"""
import argparse
import base64
import ctypes
import logging
import os
import sys
import tkinter as tk
from pathlib import Path
from tkinter import messagebox

import fitz  # PyMuPDF

import make_separator
import splitter

log = logging.getLogger("splitter")

DOC_COLORS = ["#cfe3ff", "#ffe39a", "#c4efd0", "#ffc9c9", "#e3d3ff", "#ffd9ae"]
CUT_COLOR = "#d92020"
SELECT_COLOR = "#1d6fe0"
BG = "#f3f4f6"
PREVIEW_BG = "#5b6068"
MAX_ZOOM = 6.0
FONT = "Segoe UI"


class ReviewWindow:
    """One window for one scanned PDF. After run(), .documents is the result
    (a list of page lists) or None if the scan was skipped."""

    def __init__(self, root: tk.Tk, pdf: Path, position: str):
        self.root, self.pdf = root, pdf
        self.documents: list[list[int]] | None = None
        self.doc = fitz.open(pdf)
        self.pages, self.cuts = splitter.analyze(self.doc)
        self.separators_found = len(self.doc) - len(self.pages)

        self.scale = root.winfo_fpixels("1i") / 96  # bigger on high-resolution screens
        self.hover: int | None = None
        self.selected = 0
        self.cols = 1
        self.preview_zoom = 1.0  # 1.0 = whole page fits the preview area
        self.preview_image: tk.PhotoImage | None = None
        self.preview_job = None
        self.original_order = list(self.pages)
        self.press: tuple[int, int, int] | None = None  # page pressed on, and where (x, y)
        self.dragging = False
        self.drag_xy = (0, 0)
        self.drop_at: int | None = None
        self.scroll_job = None
        self.set_thumb_size(170)

        self.win = tk.Toplevel(root)
        self.win.title(f"Split Scans - {pdf.name} {position}")
        self.win.configure(bg=BG)
        self.win.geometry(f"{int(1200 * self.scale)}x{int(760 * self.scale)}")
        self.win.state("zoomed")  # open full screen
        self.win.protocol("WM_DELETE_WINDOW", self.skip)

        top = tk.Frame(self.win, bg=BG)
        top.pack(fill="x", padx=12, pady=(10, 4))
        tk.Label(top, text=pdf.name, bg=BG, font=(FONT, 13, "bold")).pack(side="left")
        self.summary = tk.Label(top, bg=BG, font=(FONT, 11))
        self.summary.pack(side="left", padx=14)

        hint = ("Click the line between two pages to cut there (click again to undo).  "
                "Click a page to preview it on the right.  "
                "Drag a page to move it to a different place.  "
                "Keys: arrows = select, Ctrl + arrows = move page, C = cut before selected page, "
                "Ctrl + wheel = zoom.")
        if self.separators_found:
            hint += "  Cuts from printed separator sheets are already marked."
        tk.Label(self.win, text=hint, bg=BG, fg="#444", font=(FONT, 10), anchor="w").pack(
            fill="x", padx=12)

        # ---- bottom bar ----
        bottom = tk.Frame(self.win, bg=BG)
        bottom.pack(side="bottom", fill="x", padx=12, pady=10)
        self.split_button = tk.Button(bottom, command=self.split, font=(FONT, 12, "bold"),
                                      bg=SELECT_COLOR, fg="white", activebackground="#1558b5",
                                      activeforeground="white", padx=18, pady=6, relief="flat")
        self.split_button.pack(side="right")
        tk.Button(bottom, text="Skip this scan", command=self.skip, font=(FONT, 10),
                  padx=10, pady=4).pack(side="right", padx=10)
        tk.Button(bottom, text="Cut after every page", command=self.cut_all, font=(FONT, 10),
                  padx=10, pady=4).pack(side="left")
        tk.Button(bottom, text="Clear all cuts", command=self.clear_cuts, font=(FONT, 10),
                  padx=10, pady=4).pack(side="left", padx=10)
        tk.Button(bottom, text="Reset page order", command=self.reset_order, font=(FONT, 10),
                  padx=10, pady=4).pack(side="left")
        tk.Label(bottom, text="Thumbnail size", bg=BG, font=(FONT, 10)).pack(side="left", padx=(20, 4))
        self.size_slider = tk.Scale(bottom, from_=110, to=420, orient="horizontal", showvalue=False,
                                    length=int(180 * self.scale), bg=BG, highlightthickness=0)
        self.size_slider.set(170)
        self.size_slider.pack(side="left")
        self.size_slider.bind("<ButtonRelease-1>", lambda e: self.resize_thumbs())

        # ---- side by side: thumbnails | preview ----
        self.panes = tk.PanedWindow(self.win, orient="horizontal", sashwidth=int(8 * self.scale),
                                    bg="#b8bcc4", bd=0)
        self.panes.pack(fill="both", expand=True, padx=12, pady=6)

        left = tk.Frame(self.panes, bg=BG)
        self.canvas = tk.Canvas(left, bg="white", highlightthickness=1, highlightbackground="#ccc")
        bar = tk.Scrollbar(left, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.panes.add(left, minsize=int(260 * self.scale), stretch="always")

        right = tk.Frame(self.panes, bg=BG)
        tools = tk.Frame(right, bg=BG)
        tools.pack(fill="x", pady=(0, 4))
        self.preview_title = tk.Label(tools, bg=BG, font=(FONT, 11, "bold"))
        self.preview_title.pack(side="left", padx=6)
        tk.Button(tools, text="Fit", command=self.zoom_fit, font=(FONT, 10), padx=10).pack(side="right")
        tk.Button(tools, text="+", command=lambda: self.zoom_by(1.25), font=(FONT, 11, "bold"),
                  width=3).pack(side="right", padx=4)
        self.zoom_label = tk.Label(tools, bg=BG, font=(FONT, 10), width=6)
        self.zoom_label.pack(side="right")
        tk.Button(tools, text="−", command=lambda: self.zoom_by(0.8), font=(FONT, 11, "bold"),
                  width=3).pack(side="right", padx=4)
        self.preview = tk.Canvas(right, bg=PREVIEW_BG, highlightthickness=0, cursor="fleur")
        ybar = tk.Scrollbar(right, orient="vertical", command=self.preview.yview)
        xbar = tk.Scrollbar(right, orient="horizontal", command=self.preview.xview)
        self.preview.configure(yscrollcommand=ybar.set, xscrollcommand=xbar.set)
        ybar.pack(side="right", fill="y")
        xbar.pack(side="bottom", fill="x")
        self.preview.pack(side="left", fill="both", expand=True)
        self.panes.add(right, minsize=int(260 * self.scale), stretch="always")

        self.canvas.bind("<Configure>", lambda e: self.draw())
        self.canvas.bind("<Button-1>", self.on_click)
        self.canvas.bind("<B1-Motion>", self.on_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_drop)
        self.canvas.bind("<Motion>", self.on_motion)
        self.canvas.bind("<Leave>", lambda e: self.set_hover(None))
        self.preview.bind("<Configure>", lambda e: self.schedule_preview())
        self.preview.bind("<ButtonPress-1>", lambda e: self.preview.scan_mark(e.x, e.y))
        self.preview.bind("<B1-Motion>", lambda e: self.preview.scan_dragto(e.x, e.y, gain=1))
        self.win.bind("<MouseWheel>", self.on_wheel)
        self.win.bind("<Control-MouseWheel>", lambda e: self.zoom_by(1.15 if e.delta > 0 else 1 / 1.15))
        self.win.bind("<Return>", lambda e: self.split())
        self.win.bind("<Left>", lambda e: self.select(self.selected - 1))
        self.win.bind("<Right>", lambda e: self.select(self.selected + 1))
        self.win.bind("<Up>", lambda e: self.select(self.selected - self.cols))
        self.win.bind("<Down>", lambda e: self.select(self.selected + self.cols))
        self.win.bind("<Control-Left>", lambda e: self.move_selected(-1))
        self.win.bind("<Control-Right>", lambda e: self.move_selected(1))
        self.win.bind("<Escape>", lambda e: self.end_drag())
        for key in ("c", "C", "<space>"):
            self.win.bind(key, lambda e: self.toggle_cut(self.selected))
        for key in ("<plus>", "<equal>", "<KP_Add>"):
            self.win.bind(key, lambda e: self.zoom_by(1.25))
        for key in ("<minus>", "<KP_Subtract>"):
            self.win.bind(key, lambda e: self.zoom_by(0.8))
        self.win.bind("0", lambda e: self.zoom_fit())

        # once the window has reached full size, give the thumbnails ~45% of the width
        self.win.after(150, lambda: self.panes.sash_place(0, int(self.panes.winfo_width() * 0.45), 0))

    # ---- pictures -------------------------------------------------------
    def to_image(self, page_number: int, zoom: float) -> tk.PhotoImage:
        pix = self.doc[page_number].get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
        return tk.PhotoImage(data=base64.b64encode(pix.tobytes("png")))

    def set_thumb_size(self, base_width: int) -> None:
        s = self.scale
        self.thumb_w, self.thumb_h = int(base_width * s), int(base_width * 1.3 * s)
        self.gap_w, self.pad, self.label_h = int(30 * s), int(6 * s), int(22 * s)
        self.cell_w = self.gap_w + self.thumb_w + 2 * self.pad
        self.cell_h = self.thumb_h + 2 * self.pad + self.label_h + int(14 * s)
        self.thumbs = []
        for p in self.pages:
            rect = self.doc[p].rect
            self.thumbs.append(self.to_image(p, min(self.thumb_w / rect.width, self.thumb_h / rect.height)))

    def resize_thumbs(self) -> None:
        self.win.configure(cursor="watch")
        self.win.update_idletasks()
        self.set_thumb_size(self.size_slider.get())
        self.win.configure(cursor="")
        self.draw()
        self.scroll_to_selected()

    # ---- big preview ----------------------------------------------------
    def schedule_preview(self) -> None:
        """Redraw the preview shortly (avoids re-rendering on every pixel of a resize)."""
        if self.preview_job:
            self.win.after_cancel(self.preview_job)
        self.preview_job = self.win.after(60, self.draw_preview)

    def draw_preview(self) -> None:
        self.preview_job = None
        if not self.pages:
            return
        pane_w, pane_h = self.preview.winfo_width(), self.preview.winfo_height()
        if pane_w < 20 or pane_h < 20:
            return
        rect = self.doc[self.pages[self.selected]].rect
        margin = int(16 * self.scale)
        fit = min((pane_w - margin) / rect.width, (pane_h - margin) / rect.height)
        self.preview_image = self.to_image(self.pages[self.selected], fit * self.preview_zoom)
        img_w, img_h = self.preview_image.width(), self.preview_image.height()
        area_w, area_h = max(pane_w, img_w + margin), max(pane_h, img_h + margin)
        self.preview.delete("all")
        self.preview.create_image(area_w // 2, area_h // 2, image=self.preview_image)
        self.preview.configure(scrollregion=(0, 0, area_w, area_h))
        if self.preview_zoom == 1.0:
            self.preview.xview_moveto(0)
            self.preview.yview_moveto(0)
        self.zoom_label.configure(text="Fit" if self.preview_zoom == 1.0 else f"{self.preview_zoom:.0%}")
        self.preview_title.configure(text=f"Page {self.selected + 1} of {len(self.pages)}")

    def zoom_by(self, factor: float) -> None:
        new = min(MAX_ZOOM, max(1.0, self.preview_zoom * factor))
        if abs(new - 1.0) < 0.05:
            new = 1.0
        if new != self.preview_zoom:
            # keep looking at the same spot of the page while zooming
            x0, x1 = self.preview.xview()
            y0, y1 = self.preview.yview()
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            self.preview_zoom = new
            self.draw_preview()
            self.win.update_idletasks()
            x0, x1 = self.preview.xview()
            y0, y1 = self.preview.yview()
            self.preview.xview_moveto(max(0, cx - (x1 - x0) / 2))
            self.preview.yview_moveto(max(0, cy - (y1 - y0) / 2))

    def zoom_fit(self) -> None:
        self.preview_zoom = 1.0
        self.draw_preview()

    # ---- thumbnail layout -----------------------------------------------
    def cell_origin(self, k: int) -> tuple[int, int]:
        return (k % self.cols) * self.cell_w, (k // self.cols) * self.cell_h

    def locate(self, event) -> tuple[str, int] | None:
        """What is under the mouse: ('gap', k) = the line before page k, or ('page', k)."""
        x, y = self.canvas.canvasx(event.x), self.canvas.canvasy(event.y)
        col, row = int(x // self.cell_w), int(y // self.cell_h)
        if col >= self.cols or col < 0 or row < 0:
            return None
        k = row * self.cols + col
        if not 0 <= k < len(self.pages):
            return None
        if x - col * self.cell_w < self.gap_w:
            return ("gap", k) if k > 0 else None
        return ("page", k)

    def draw(self) -> None:
        c = self.canvas
        self.cols = max(1, c.winfo_width() // self.cell_w)
        c.delete("all")
        file_number, page_in_file = 0, 0
        for k in range(len(self.pages)):
            if k == 0 or k in self.cuts:
                file_number, page_in_file = file_number + 1, 0
            page_in_file += 1
            x, y = self.cell_origin(k)
            y += self.pad
            bottom = y + self.thumb_h + 2 * self.pad

            if k > 0:  # the clickable line before this page
                mid = x + self.gap_w // 2
                if k in self.cuts:
                    c.create_line(mid, y, mid, bottom, fill=CUT_COLOR, width=5)
                    c.create_text(mid, y + self.thumb_h // 2, text="✂", fill=CUT_COLOR,
                                  font=("Segoe UI Symbol", 16, "bold"))
                elif self.hover == k:
                    c.create_line(mid, y, mid, bottom, fill=CUT_COLOR, width=3, dash=(6, 4))
                else:
                    c.create_line(mid, y, mid, bottom, fill="#c8c8c8", width=1, dash=(3, 5))

            left = x + self.gap_w
            right = left + self.thumb_w + 2 * self.pad
            color = DOC_COLORS[(file_number - 1) % len(DOC_COLORS)]
            c.create_rectangle(left, y, right, bottom + self.label_h, fill=color, outline="")
            c.create_image(left + self.pad + self.thumb_w // 2, y + self.pad + self.thumb_h // 2,
                           image=self.thumbs[k])
            c.create_text(left + self.pad + self.thumb_w // 2, bottom + self.label_h // 2,
                          text=f"File {file_number}  ·  page {page_in_file}", font=(FONT, 9))
            if k == self.selected:
                c.create_rectangle(left, y, right, bottom + self.label_h, outline=SELECT_COLOR, width=4)

        rows = -(-len(self.pages) // self.cols)
        c.configure(scrollregion=(0, 0, self.cols * self.cell_w, rows * self.cell_h + self.pad))
        files = len(self.cuts) + 1 if self.pages else 0
        self.summary.configure(
            text=f"{len(self.pages)} pages  →  {files} file{'s' if files != 1 else ''}")
        self.split_button.configure(
            text=f"Split into {files} file{'s' if files != 1 else ''}  (Enter)",
            state="normal" if files else "disabled")

    def scroll_to_selected(self) -> None:
        """Scrolls the thumbnails so the selected page is on screen."""
        rows = -(-len(self.pages) // self.cols)
        total = rows * self.cell_h + self.pad
        top = (self.selected // self.cols) * self.cell_h
        view_top = self.canvas.canvasy(0)
        view_h = self.canvas.winfo_height()
        if top < view_top:
            self.canvas.yview_moveto(top / total)
        elif top + self.cell_h > view_top + view_h:
            self.canvas.yview_moveto((top + self.cell_h - view_h) / total)

    # ---- actions --------------------------------------------------------
    def select(self, k: int) -> None:
        if 0 <= k < len(self.pages) and k != self.selected:
            self.selected = k
            self.preview_zoom = 1.0
            self.draw()
            self.scroll_to_selected()
            self.draw_preview()

    def toggle_cut(self, k: int) -> None:
        if 0 < k < len(self.pages):
            self.cuts.symmetric_difference_update({k})
            self.draw()

    def set_hover(self, k: int | None) -> None:
        if k != self.hover:
            self.hover = k
            self.draw()

    def on_motion(self, event) -> None:
        hit = self.locate(event)
        self.canvas.configure(cursor="hand2" if hit else "")
        self.set_hover(hit[1] if hit and hit[0] == "gap" else None)

    def on_click(self, event) -> None:
        hit = self.locate(event)
        if not hit:
            return
        kind, k = hit
        if kind == "gap":
            self.toggle_cut(k)
        else:
            self.select(k)
            self.press = (k, event.x, event.y)  # may turn into a drag

    # ---- dragging a page to a new place ---------------------------------
    def on_drag(self, event) -> None:
        if self.press is None:
            return
        if not self.dragging:
            _, x0, y0 = self.press
            if abs(event.x - x0) + abs(event.y - y0) < 8 * self.scale:
                return  # still just a click
            self.dragging = True
            self.canvas.configure(cursor="fleur")
        self.drag_xy = (event.x, event.y)
        self.show_drop()
        if self.scroll_job is None:
            self.auto_scroll()

    def show_drop(self) -> None:
        """Works out where the dragged page would land and marks the spot with a line."""
        c, n = self.canvas, len(self.pages)
        x, y = c.canvasx(self.drag_xy[0]), c.canvasy(self.drag_xy[1])
        col = min(self.cols - 1, max(0, int(x // self.cell_w)))
        k = max(0, int(y // self.cell_h)) * self.cols + col
        after = k >= n or x > col * self.cell_w + self.gap_w + self.pad + self.thumb_w / 2
        k = min(k, n - 1)
        self.drop_at = k + 1 if after else k
        c.delete("drop")
        src = self.press[0]
        if self.drop_at in (src, src + 1):  # would not move
            self.drop_at = None
            return
        cx, cy = self.cell_origin(k)
        if not after:
            line_x = cx + self.gap_w // 2
        elif k % self.cols < self.cols - 1:
            line_x = cx + self.cell_w + self.gap_w // 2
        else:  # end of a row: no gap to the right, so hug the page edge
            line_x = cx + self.cell_w - 3
        top = cy + self.pad
        c.create_line(line_x, top, line_x, top + self.thumb_h + 2 * self.pad + self.label_h,
                      fill=SELECT_COLOR, width=max(5, int(6 * self.scale)), tags="drop")

    def auto_scroll(self) -> None:
        """While dragging near the top or bottom edge, scroll the thumbnails."""
        self.scroll_job = None
        if not self.dragging:
            return
        edge, y = int(40 * self.scale), self.drag_xy[1]
        step = -1 if y < edge else 1 if y > self.canvas.winfo_height() - edge else 0
        if step:
            self.canvas.yview_scroll(step, "units")
            self.show_drop()
            self.scroll_job = self.win.after(120, self.auto_scroll)

    def end_drag(self) -> tuple[int, int] | None:
        """Stops any drag. Returns (from, to) if a page was being dropped somewhere new."""
        result = None
        if self.dragging and self.press and self.drop_at is not None:
            result = (self.press[0], self.drop_at)
        if self.scroll_job:
            self.win.after_cancel(self.scroll_job)
        self.press, self.dragging, self.drop_at, self.scroll_job = None, False, None, None
        self.canvas.delete("drop")
        self.canvas.configure(cursor="")
        return result

    def on_drop(self, event) -> None:
        move = self.end_drag()
        if move:
            self.move(*move)

    def move(self, src: int, dst: int) -> None:
        """Moves page number `src` so it sits before the page now at `dst`."""
        pages, cuts = splitter.move_page(self.pages, self.cuts, src, dst)
        if pages == self.pages:
            return
        new = dst - 1 if dst > src else dst
        self.thumbs.insert(new, self.thumbs.pop(src))
        self.pages, self.cuts, self.selected = pages, cuts, new
        self.draw()
        self.scroll_to_selected()
        self.draw_preview()

    def move_selected(self, step: int) -> None:
        self.move(self.selected, self.selected + (2 if step > 0 else -1))

    def reset_order(self) -> None:
        """Puts the pages back in scanned order. Pages that start a file still start one."""
        if self.pages == self.original_order:
            return
        thumb_of = dict(zip(self.pages, self.thumbs))
        starters = {self.pages[k] for k in self.cuts}
        shown = self.pages[self.selected]
        self.pages = list(self.original_order)
        self.thumbs = [thumb_of[p] for p in self.pages]
        self.cuts = {k for k, p in enumerate(self.pages) if k > 0 and p in starters}
        self.selected = self.pages.index(shown)
        self.draw()
        self.scroll_to_selected()
        self.draw_preview()

    def on_wheel(self, event) -> None:
        """The wheel scrolls whichever side the mouse is over."""
        if event.state & 0x0004:  # Ctrl held: zoom, handled separately
            return
        under = self.win.winfo_containing(event.x_root, event.y_root)
        target = self.preview if under is self.preview else self.canvas
        target.yview_scroll(-event.delta // 120 * 3, "units")

    def cut_all(self) -> None:
        self.cuts = set(range(1, len(self.pages)))
        self.draw()

    def clear_cuts(self) -> None:
        self.cuts = set()
        self.draw()

    def split(self) -> None:
        if self.pages:
            self.documents = splitter.group(self.pages, self.cuts)
            self.close()

    def skip(self) -> None:
        self.documents = None
        self.close()

    def close(self) -> None:
        if self.preview_job:
            self.win.after_cancel(self.preview_job)
        if self.scroll_job:
            self.win.after_cancel(self.scroll_job)
        self.doc.close()
        self.win.destroy()

    def run(self) -> list[list[int]] | None:
        self.win.lift()
        self.win.focus_force()
        self.root.wait_window(self.win)
        return self.documents


HOW_TO = """How to use Split Scans

1. Scan your stack of documents as one PDF into this folder:
   {inbox}

2. Run Split Scans again. Every page is shown; click between
   two pages wherever a new document starts, then press Split.

3. The separate files appear in the "split_files" folder.
   The untouched scan is kept in "backup_of_scans".

Optional: print PRINT_ME_separator_sheet.pdf and put a copy
between documents before scanning. Those cuts are then
marked for you automatically."""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--folder", type=Path, default=splitter.home_folder())
    parser.add_argument("--once", action="store_true",
                        help="no window: split at printed separator sheets only, then exit")
    args = parser.parse_args()
    inbox = args.folder.resolve()

    out_dir, backup_dir = inbox / "split_files", inbox / "backup_of_scans"
    out_dir.mkdir(exist_ok=True)
    backup_dir.mkdir(exist_ok=True)
    splitter.setup_logging(inbox)
    sheet = inbox / splitter.EXAMPLE_SHEET
    if not sheet.exists():  # first run in this folder
        make_separator.write_sheet(sheet)

    if args.once:
        splitter.run(inbox, once=True)
        return

    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # sharp text on high-resolution screens
    except Exception:
        pass
    root = tk.Tk()
    root.withdraw()

    pdfs = splitter.waiting_pdfs(inbox)
    if not pdfs:
        log.info("No PDFs found to split")
        messagebox.showinfo("Split Scans", "There are no scanned PDFs waiting.\n\n"
                            + HOW_TO.format(inbox=inbox))
        return

    created = 0
    for n, pdf in enumerate(pdfs, 1):
        if not splitter.is_free(pdf):
            log.info("%s is still open in another program - skipped", pdf.name)
            messagebox.showwarning("Split Scans", f"{pdf.name} is still open in another program "
                                   "(or still being scanned).\nClose it and run this again.")
            continue
        try:
            documents = ReviewWindow(root, pdf, f"({n} of {len(pdfs)})").run()
            if documents is None:
                log.info("%s skipped - left in place", pdf.name)
                continue
            created += splitter.save_documents(pdf, documents, out_dir, backup_dir)
        except Exception as error:
            log.exception("Could not split %s - left in place", pdf.name)
            messagebox.showerror("Split Scans", f"Could not split {pdf.name}:\n{error}")

    if created:
        messagebox.showinfo("Split Scans", f"Done - created {created} file{'s' if created != 1 else ''} "
                            "in the split_files folder.\nThe folder will open now.")
        os.startfile(out_dir)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:  # the packed app has no console, so show problems in a box
        log.exception("Split Scans could not start")
        try:
            messagebox.showerror("Split Scans", f"Split Scans hit a problem:\n\n{error}")
        except Exception:
            pass
        sys.exit(1)
