"""
merger.py - Combines PDF and image files into a single structured PDF.

Responsibilities:
  - Convert images to PDF pages with DPI and page size options
  - Merge all pages into one file while tracking page positions
  - Generate hierarchical PDF outlines based on folder structure
  - Inject optional PDF metadata (title, author, keywords, etc.)
  - Clean up temporary image-to-PDF conversions after merge
"""

import math
import tempfile
from PIL import Image, ImageOps, ImageSequence
from typing import Any
from pathlib import Path
from pypdf import PdfReader, PdfWriter
from rich.progress import track
from rich.console import Console


MIN_DPI = 150


def merge(tree: list[dict[str, Any]],
          console: Console,
          pretty_labels: bool = False,
          page_size: str | None = None,
          dpi: int | None = None) -> tuple[PdfWriter, list[Path], int]:

    writer = PdfWriter()
    tempfiles: list[Path] = []
    parents: dict[Path, Any] = {}
    folders = {x["path"]: x for x in tree if x["type"] == "folder"}

    page_index = 0
    failures = 0

    for item in track(tree, description="Merging PDFs"):
        item_dpi = _resolve_item_dpi(item, folders, dpi)
        tmp, num_pages, ok = _insert_into_pdf(writer, item, page_size, item_dpi, console)
        if tmp is not None:
            tempfiles.append(tmp)
        if not ok:
            failures += 1

        item["pages"] = num_pages
        item["page"] = page_index
        page_index += num_pages

    # Outlines are added only once every page exists. A folder contributes no
    # pages of its own, so its target page is always inserted later; adding its
    # bookmark inline made pypdf fall back to a bare page number, which is only
    # valid for remote destinations and leaves same-document links unresolvable.
    for item in tree:
        if item["type"] == "img" and folders[item["path"].parent].get("only_images"):
            continue

        outline = _add_outline(writer, item, parents.get(item["path"].parent), pretty_labels, console)
        if item["type"] == "folder":
            parents[item["path"]] = outline

    return writer, tempfiles, failures


def add_metadata(writer, title, author, subject, keywords, creator):
    keys = ["/Title", "/Author", "/Subject", "/Keywords", "/Creator"]
    vals = [title, author, subject, keywords, creator]
    metadata = {k: v for k,v in zip(keys,vals) if v is not None}
    writer.add_metadata(metadata)


def clear_temp_files(tempfiles: list[Path], console: Console):
    for tmp in tempfiles:
        try:
            tmp.unlink()
        except Exception as e:
            console.print(f"[yellow][!] Warning: could not delete temp file {tmp}: {e}[/]")


def _resolve_item_dpi(item: dict[str, Any], folders: dict[Path, Any], dpi: int | None) -> int | None:
    """Per-folder .dpi override; falls back to the global setting."""
    if item["type"] != "img":
        return dpi
    return folders[item["path"].parent].get("dpi") or dpi


def _insert_into_pdf(writer: PdfWriter, item: dict[str, Any], page: str, dpi: int | None, console: Console) -> tuple[Path | None, int, bool]:
    if item["type"] == "pdf":
        try:
            reader = PdfReader(item["path"])
            for page_obj in reader.pages:
                writer.add_page(page_obj)
            return None, len(reader.pages), True
        except Exception as e:
            console.print(f"[red][!] Failed to add PDF {item['path']}: {e}[/]")
            return None, 0, False

    elif item["type"] == "img":
        try:
            tmp = _convert_img_to_pdf(str(item["path"]), page, dpi)
            reader = PdfReader(str(tmp))
            for page_obj in reader.pages:
                writer.add_page(page_obj)
            return tmp, len(reader.pages), True
        except Exception as e:
            console.print(f"[red][!] Failed to convert image {item['path']} to PDF: {e}[/]")
            return None, 0, False

    return None, 0, True


def _add_outline(writer: PdfWriter, item: dict[str, Any], parent: Any, pretty_labels: bool, console: Console) -> Any:
    if "page" not in item or item["page"] is None:
        return None

    if item["type"] != "folder" and item.get("pages", 0) == 0:
        return None

    # Nothing landed in the document for this item (e.g. every file under a
    # folder failed to convert), so there is no page to point at.
    if item["page"] >= len(writer.pages):
        return None

    if item["type"] == "folder":
        # Honor a folder's .title (resolved into item["title"]); fall back to the
        # folder name, prettified only when -p is set and no explicit .title exists.
        title, name = item.get("title"), item["path"].name
        if title and title != name:
            label = title
        else:
            label = _prettify_label(name) if pretty_labels else name
    else:
        label = item.get("label", item["path"].stem)
        if pretty_labels and "label" not in item:
            label = _prettify_label(label)

    try:
        # Pass the page itself, not its index, so the destination is always an
        # indirect page reference.
        return writer.add_outline_item(
            title=label,
            page_number=writer.pages[item["page"]],
            parent=parent)
    except Exception as e:
        console.print(f"[yellow][!] Failed to add outline for {item['path']}: {e}[/]")
        return None


def _convert_img_to_pdf(file: str, page: str, dpi: int | None) -> Path:
    with Image.open(file) as img:
        # Multi-frame formats (e.g. multi-page TIFF) become one PDF page each.
        pages = []
        for frame in ImageSequence.Iterator(img):
            frame = ImageOps.exif_transpose(frame)
            rgb = _flatten_to_white(frame)

            # No explicit DPI: fit the page canvas to the image so the source
            # is never downsampled (MIN_DPI floor for small images).
            use_dpi = dpi or _fit_dpi(rgb.size, page)
            if page is not None and page != "none":
                rgb = _resize_and_center(rgb, _get_canvas_size(page, use_dpi))
            pages.append((rgb, use_dpi))

        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".pdf")
        tmp.close()

        first, first_dpi = pages[0]
        if len(pages) > 1:
            first.save(tmp.name, format="PDF", dpi=(first_dpi, first_dpi),
                       save_all=True, append_images=[p for p, _ in pages[1:]])
        else:
            first.save(tmp.name, format="PDF", dpi=(first_dpi, first_dpi))

        return Path(tmp.name)


def _flatten_to_white(image: Image.Image) -> Image.Image:
    """Composite transparency onto white; a bare convert("RGB") drops the
    alpha channel and turns transparent areas black."""
    has_alpha = image.mode in ("RGBA", "LA") or \
                (image.mode == "P" and "transparency" in image.info)
    if has_alpha:
        rgba = image.convert("RGBA")
        background = Image.new("RGB", rgba.size, "white")
        background.paste(rgba, mask=rgba.getchannel("A"))
        return background

    return image.convert("RGB")


def _fit_dpi(size: tuple[int, int], page: str | None) -> int:
    inches = _page_inches(page)
    if inches is None:
        return MIN_DPI

    needed = max(size[0] / inches[0], size[1] / inches[1])
    return max(MIN_DPI, math.ceil(needed))


def _resize_and_center(image: Image.Image, target_size: tuple[int, int]) -> Image.Image:
    canvas = Image.new("RGB", target_size, "white")

    image.thumbnail(target_size, Image.Resampling.LANCZOS)

    offset_x = (target_size[0] - image.width) // 2
    offset_y = (target_size[1] - image.height) // 2
    canvas.paste(image, (offset_x, offset_y))

    return canvas


def _page_inches(page: str | None) -> tuple[float, float] | None:
    if page == "letter":
        return 8.5, 11
    elif page == "a4":
        return 8.27, 11.69
    else:
        return None


def _get_canvas_size(page: str, dpi: int) -> tuple[int, int] | None:
    inches = _page_inches(page)
    if inches is None:
        return None

    return int(inches[0] * dpi), int(inches[1] * dpi)


def _prettify_label(label: str) -> str:
    return label.replace("_", " ").strip().capitalize()
