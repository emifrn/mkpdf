import pytest
from pathlib import Path
from PIL import Image
from pypdf import PdfWriter


@pytest.fixture
def make_pdf():
    def _make(path: Path, pages: int = 1, size: tuple[int, int] = (200, 200)) -> Path:
        writer = PdfWriter()
        for _ in range(pages):
            writer.add_blank_page(*size)
        with open(path, "wb") as f:
            writer.write(f)
        return Path(path)
    return _make


@pytest.fixture
def make_img():
    def _make(path: Path, size: tuple[int, int] = (100, 80), color="white",
              mode: str = "RGB", **save_kwargs) -> Path:
        Image.new(mode, size, color).save(path, **save_kwargs)
        return Path(path)
    return _make
