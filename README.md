# Split Scans

Split one big scanned PDF into separate documents. Scan a whole stack at once, then click where each document starts.

![The review screen: page thumbnails on the left, a large preview on the right](screenshot.png)

## Download

**[Download SplitScans.exe](../../releases/latest/download/SplitScans.exe)** (Windows, about 50 MB, nothing else to install)

Windows will warn that the app is from an unknown publisher, because it is not code-signed:

- If your browser says the file "isn't commonly downloaded", choose **Keep**.
- If Windows shows "Windows protected your PC", click **More info**, then **Run anyway**.

## How to use it

1. Put `SplitScans.exe` in the folder you want to scan into. The first time you run it, it creates what it needs there.
2. Scan your stack of documents as one PDF into that folder (not into a subfolder).
3. Double-click `SplitScans.exe`. It takes a few seconds to open.
4. If pages were scanned out of order, drag each one to where it belongs.
5. Click the line between two pages wherever a new document starts. Click it again to undo.
6. Press **Split** (or Enter).

The separate files appear in `split_files`, named with the date and a running number, such as `2026-12-03_split_file_1.pdf`. The untouched scan is moved to `backup_of_scans`.

### In the review screen

| Action | How |
|---|---|
| Cut before a page | Click the line to its left, or select the page and press `C` |
| Preview a page | Click it, or move with the arrow keys |
| Move a page | Drag it to its new place (a blue line shows where it will land; `Esc` cancels), or select it and press Ctrl + Left / Right |
| Undo all moves | **Reset page order** |
| Zoom the preview | `+` / `-` buttons or keys, or Ctrl + mouse wheel; `0` fits the page |
| Move around a zoomed page | Drag it |
| Bigger thumbnails | Slider at the bottom left |
| One file per page | **Cut after every page** |

### Optional: printed separator sheets

Print `PRINT_ME_separator_sheet.pdf` (created next to the app) and put a copy between documents before scanning. The app recognises the QR code, removes those sheets, and marks the cuts for you, so you only have to press Split. Print it double-sided if you scan double-sided.

## Running from source

Needs Python 3.12 on Windows.

```
python -m pip install pymupdf zxing-cpp numpy segno
python review.py --folder C:\path\to\scan\folder
```

`build_exe.bat` rebuilds `SplitScans.exe` with PyInstaller.
