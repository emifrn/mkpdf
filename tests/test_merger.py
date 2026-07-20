import math

from PIL import Image
from pypdf import PdfReader
from rich.console import Console

from mkpdf.walker import select_paths, build_tree_description
from mkpdf.merger import (
    merge, clear_temp_files, MIN_DPI,
    _convert_img_to_pdf, _flatten_to_white, _fit_dpi, _get_canvas_size,
)


def console():
    return Console(quiet=True)


# --- fix 3: multi-page TIFF keeps all pages ----------------------------------

def test_multipage_tiff_all_frames(tmp_path):
    frames = [Image.new("RGB", (50, 50), c) for c in ("red", "green", "blue")]
    src = tmp_path / "multi.tiff"
    frames[0].save(src, save_all=True, append_images=frames[1:])

    out = _convert_img_to_pdf(str(src), "none", 150)
    try:
        assert len(PdfReader(str(out)).pages) == 3
    finally:
        out.unlink()


# --- fix 4: EXIF orientation honored ------------------------------------------

def test_exif_orientation_applied(tmp_path):
    img = Image.new("RGB", (100, 50), "white")
    exif = Image.Exif()
    exif[274] = 6  # Rotate 90 CW
    src = tmp_path / "rotated.jpg"
    img.save(src, exif=exif)

    out = _convert_img_to_pdf(str(src), "none", 150)
    try:
        box = PdfReader(str(out)).pages[0].mediabox
        assert box.height > box.width  # 100x50 landscape becomes 50x100 portrait
    finally:
        out.unlink()


# --- fix 6: default DPI never downsamples -------------------------------------

def test_fit_dpi_scales_canvas_to_image():
    assert _fit_dpi((2550, 3300), "letter") == 300
    assert _fit_dpi((100, 100), "letter") == MIN_DPI
    assert _fit_dpi((10000, 10000), "none") == MIN_DPI


def test_letter_canvas_holds_scan_unshrunk(tmp_path):
    src = tmp_path / "scan.jpg"
    Image.new("RGB", (2550, 3300), "white").save(src)

    out = _convert_img_to_pdf(str(src), "letter", None)
    try:
        page = PdfReader(str(out)).pages[0]
        # Canvas fitted at 300 DPI: full letter size, and the embedded image
        # was not thumbnailed down.
        assert math.isclose(float(page.mediabox.width), 8.5 * 72, abs_tol=1)
        images = page.images
        assert images[0].image.size == (2550, 3300)
    finally:
        out.unlink()


def test_explicit_dpi_still_downsamples(tmp_path):
    src = tmp_path / "scan.jpg"
    Image.new("RGB", (2550, 3300), "white").save(src)

    out = _convert_img_to_pdf(str(src), "letter", 150)
    try:
        page = PdfReader(str(out)).pages[0]
        assert page.images[0].image.size == _get_canvas_size("letter", 150)
    finally:
        out.unlink()


# --- fix 7: per-folder .dpi override -------------------------------------------

def test_folder_dpi_overrides_global(tmp_path):
    Image.new("RGB", (300, 300), "white").save(tmp_path / "img.png")
    (tmp_path / ".dpi").write_text("300")

    files, _ = select_paths(tmp_path)
    tree = build_tree_description(files)
    writer, tempfiles, failures = merge(tree, console=console(), page_size="none", dpi=None)

    try:
        # 300 px at 300 dpi -> exactly 1 inch = 72 pt
        box = writer.pages[0].mediabox
        assert math.isclose(float(box.width), 72, abs_tol=1)
        assert failures == 0
    finally:
        clear_temp_files(tempfiles, console=console())


# --- fix 8: transparency flattens to white -------------------------------------

def test_alpha_composites_onto_white():
    rgba = Image.new("RGBA", (4, 4), (0, 0, 0, 0))
    assert _flatten_to_white(rgba).getpixel((0, 0)) == (255, 255, 255)


def test_opaque_image_unchanged():
    rgb = Image.new("RGB", (4, 4), (10, 20, 30))
    assert _flatten_to_white(rgb).getpixel((0, 0)) == (10, 20, 30)


# --- fix 11: outline destinations are real page references -----------------------

def test_outline_destinations_resolve(tmp_path):
    for folder, count in (("a-first", 2), ("b-second", 3)):
        (tmp_path / folder).mkdir()
        for i in range(count):
            Image.new("RGB", (50, 50), "white").save(tmp_path / folder / f"p{i}.png")

    files, _ = select_paths(tmp_path)
    tree = build_tree_description(files)
    writer, tempfiles, _ = merge(tree, console=console(), page_size="none")

    out = tmp_path / "out.pdf"
    try:
        with open(out, "wb") as f:
            writer.write(f)
    finally:
        clear_temp_files(tempfiles, console=console())

    reader = PdfReader(out)
    flat = []

    def walk(items):
        for it in items:
            walk(it) if isinstance(it, list) else flat.append(it)

    walk(reader.outline)

    titles = [it.title for it in flat]
    assert titles == [tmp_path.name, "a-first", "b-second"]

    # A bare page number would make this return None.
    pages = [reader.get_destination_page_number(it) for it in flat]
    assert pages == [0, 0, 2]

    from pypdf.generic import IndirectObject
    for it in flat:
        assert isinstance(it.dest_array[0], IndirectObject)


def test_outline_skipped_when_subtree_produced_no_pages(tmp_path):
    (tmp_path / "broken").mkdir()
    (tmp_path / "broken" / "bad.jpg").write_text("not an image")

    files, _ = select_paths(tmp_path)
    tree = build_tree_description(files)
    writer, tempfiles, failures = merge(tree, console=console(), page_size="none")

    try:
        assert failures == 1
        assert len(writer.pages) == 0
    finally:
        clear_temp_files(tempfiles, console=console())


# --- fix 9: merge reports failures ----------------------------------------------

def test_merge_counts_corrupt_files(tmp_path):
    (tmp_path / "broken.jpg").write_text("this is not an image")
    Image.new("RGB", (50, 50), "white").save(tmp_path / "good.png")

    files, _ = select_paths(tmp_path)
    tree = build_tree_description(files)
    writer, tempfiles, failures = merge(tree, console=console(), page_size="none")

    try:
        assert failures == 1
        assert len(writer.pages) == 1
    finally:
        clear_temp_files(tempfiles, console=console())
