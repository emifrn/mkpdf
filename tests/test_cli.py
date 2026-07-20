import os
import subprocess
import sys
from pathlib import Path

from PIL import Image

REPO_ROOT = Path(__file__).resolve().parent.parent


def run_cli(*args, env_extra=None):
    env = os.environ.copy()
    # Test the repo code, not whatever mkpdf is installed in site-packages.
    env["PYTHONPATH"] = str(REPO_ROOT)
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [sys.executable, "-m", "mkpdf.cli", *map(str, args)],
        capture_output=True, text=True, env=env,
    )


def test_success_exits_zero(tmp_path):
    Image.new("RGB", (50, 50), "white").save(tmp_path / "page.png")
    out = tmp_path / "out.pdf"

    result = run_cli(tmp_path, "-o", out)

    assert result.returncode == 0
    assert out.exists()


# --- fix 9: failures surface in the exit code ---------------------------------

def test_corrupt_input_exits_nonzero_but_writes_output(tmp_path):
    Image.new("RGB", (50, 50), "white").save(tmp_path / "good.png")
    (tmp_path / "broken.jpg").write_text("not an image")
    out = tmp_path / "out.pdf"

    result = run_cli(tmp_path, "-o", out)

    assert result.returncode == 1
    assert out.exists()  # partial output still written, with a warning


def test_nothing_to_merge_exits_nonzero(tmp_path):
    (tmp_path / "notes.txt").write_text("unsupported")

    result = run_cli(tmp_path, "-o", tmp_path / "out.pdf")

    assert result.returncode == 1


# --- fix 5: second run does not swallow the first run's output -----------------

def test_rerun_ignores_previous_output(tmp_path):
    Image.new("RGB", (50, 50), "white").save(tmp_path / "page.png")
    out = tmp_path / "out.pdf"

    assert run_cli(tmp_path, "-o", out).returncode == 0
    assert run_cli(tmp_path, "-o", out).returncode == 0

    from pypdf import PdfReader
    assert len(PdfReader(out).pages) == 1  # not 2


# --- fix 10: temp files cleaned up even when the write fails --------------------

def test_tempfiles_cleaned_on_write_failure(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    Image.new("RGB", (50, 50), "white").save(src / "page.png")

    tmpdir = tmp_path / "tmpdir"
    tmpdir.mkdir()

    result = run_cli(src, "-o", tmp_path / "no" / "such" / "dir" / "out.pdf",
                     env_extra={"TMPDIR": str(tmpdir)})

    assert result.returncode != 0
    assert list(tmpdir.iterdir()) == []
