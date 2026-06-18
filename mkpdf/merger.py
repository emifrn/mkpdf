"""
merger.py - Combines PDF and image files into a single structured PDF.

Responsibilities:
  - Convert images to PDF pages with DPI and page size options
  - Merge all pages into one file while tracking page positions
  - Generate hierarchical PDF outlines based on folder structure
  - Inject optional PDF metadata (title, author, keywords, etc.)
  - Clean up temporary image-to-PDF conversions after merge
"""

import tempfile
from PIL import Image
from typing import Any
from pathlib import Path
from pypdf import PdfReader, PdfWriter
from rich.progress import track
from rich.console import Console


def merge(tree: list[dict[str, Any]],
          console: Console,
          pretty_labels: bool = False,
          page_size: str = None,
          dpi: int = 150) -> tuple[PdfWriter, list[Path]]:

    writer = PdfWriter()
    tempfiles: list[Path] = []
    parents: dict[Path, Any] = {}
    folders = {x["path"]: x for x in tree if x["type"] == "folder"}

    page_index = 0

    for item in track(tree, description="Merging PDFs"):
        tmp, num_pages = _insert_into_pdf(writer, item, page_size, dpi, console)
        if tmp is not None:
            tempfiles.append(tmp)

        item["pages"] = num_pages
        item["page"] = page_index
        page_index += num_pages

        if item["type"] == "img" and folders[item["path"].parent].get("only_images"):
            continue

        outline = _add_outline(writer, item, parents.get(item["path"].parent), pretty_labels, console)
        if item["type"] == "folder":
            parents[item["path"]] = outline

    return writer, tempfiles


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


def _insert_into_pdf(writer: PdfWriter, item: dict[str, Any], page: str, dpi: int, console: Console) -> tuple[Path | None, int]:
    if item["type"] == "pdf":
        try:
            reader = PdfReader(item["path"])
            for page_obj in reader.pages:
                writer.add_page(page_obj)
            return None, len(reader.pages)
        except Exception as e:
            console.print(f"[red][!] Failed to add PDF {item['path']}: {e}[/]")
            return None, 0

    elif item["type"] == "img":
        try:
            tmp = _convert_img_to_pdf(str(item["path"]), page, dpi)
            reader = PdfReader(str(tmp))
            for page_obj in reader.pages:
                writer.add_page(page_obj)
            return tmp, len(reader.pages)
        except Exception as e:
            console.print(f"[red][!] Failed to convert image {item['path']} to PDF: {e}[/]")
            return None, 0

    return None, 0


def _add_outline(writer: PdfWriter, item: dict[str, Any], parent: Any, pretty_labels: bool, console: Console) -> Any:
    if "page" not in item or item["page"] is None:
        return None

    if item["type"] != "folder" and item.get("pages", 0) == 0:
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
        return writer.add_outline_item(
            title=label,
            page_number=item["page"],
            parent=parent)
    except Exception as e:
        console.print(f"[yellow][!] Failed to add outline for {item['path']}: {e}[/]")
        return None


def _convert_img_to_pdf(file: str, page: str, dpi: int) -> Path:
    with Image.open(file) as img:
        rgb = img.convert("RGB")
        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".pdf")
        tmp.close()

        if page is not None and page != "none":
            canvas = _resize_and_center(rgb, _get_canvas_size(page, dpi))
            canvas.save(tmp.name, format="PDF", dpi=(dpi, dpi))
        else:
            rgb.save(tmp.name, format="PDF", dpi=(dpi, dpi))

        return Path(tmp.name)


def _resize_and_center(image: Image.Image, target_size: tuple[int, int]) -> Image.Image:
    canvas = Image.new("RGB", target_size, "white")

    image.thumbnail(target_size, Image.Resampling.LANCZOS)

    offset_x = (target_size[0] - image.width) // 2
    offset_y = (target_size[1] - image.height) // 2
    canvas.paste(image, (offset_x, offset_y))

    return canvas


def _get_canvas_size(page: str, dpi: int) -> tuple[int, int] | None:
    if page == "letter":
        return int(8.5 * dpi), int(11 * dpi)
    elif page == "a4":
        return int(8.27 * dpi), int(11.69 * dpi)
    else:
        return None


def _prettify_label(label: str) -> str:
    return label.replace("_", " ").strip().capitalize()
