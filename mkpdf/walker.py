"""
walker.py - Scans a directory structure and builds a file list based on filtering
rules and metadata control files like .ignore, .order, .label, etc.
"""

import re
from re import Pattern
from typing import Any
from pathlib import Path
from collections.abc import Sequence


def select_paths(root: Path,
           includes: Sequence[str] | None = None,
           excludes: Sequence[str] | None = None,
           output: Path | None = None) -> tuple[list[Path], list[Path]]:

    selection = []
    skipped = []
    root = Path(root).resolve()
    output = output.resolve() if output is not None else None

    def walk(current_path, rel_parts=None):
        if rel_parts is None:
            rel_parts = []

        if _should_ignore(current_path):
            return

        # Excludes prune folders early; includes are matched against files
        # only, so a folder is still walked when its own path does not match
        # (its files decide). The root itself is never filtered.
        rel_path = Path(*rel_parts) if rel_parts else Path('.')
        if rel_parts and not _match_filters(rel_path, None, excludes):
            return

        order_file = current_path / ".order"
        children = sorted(current_path.iterdir(), key=lambda p: p.name.lower())

        if order_file.exists():
            preferred = _load_dotfile_lines(order_file)
            preferred_map = {name: i for i, name in enumerate(preferred)}
            # Listed names first, in .order sequence; unlisted names after,
            # alphabetically. (Deterministic — no hash(), which is randomized
            # per process and may be negative.)
            children.sort(key=lambda p: (0, preferred_map[p.name], "") if p.name in preferred_map
                                        else (1, 0, p.name.lower()))

        selection.append(current_path)

        for child in children:
            if child.name.startswith("."):
                continue

            # Never merge the output of a previous run into this one.
            if output is not None and child.is_file() and child.resolve() == output:
                continue

            if not _is_valid(child):
                if child.is_file() and _match_filters(rel_path / child.name, includes, excludes):
                    skipped.append(child)
                continue

            if child.is_dir():
                walk(child, rel_parts + [child.name])
            elif _match_filters(rel_path / child.name, includes, excludes):
                selection.append(child)

    walk(root)

    return _prune_empty_folders(selection), skipped


def _prune_empty_folders(selection: list[Path]) -> list[Path]:
    """Drop folders with no selected file anywhere beneath them, so include
    filters do not leave a skeleton of empty outline entries."""
    files = [p for p in selection if not p.is_dir()]
    return [p for p in selection
            if not p.is_dir() or any(f.is_relative_to(p) for f in files)]


def build_tree_description(files: list[Path]) -> list[dict[str, Any]]:
    folders = {}
    for path in files:
        if path.is_dir():
            folders[path] = _describe_folder(path)

    tree = []
    for path in files:
        if path.is_dir():
            tree.append(folders[path])
        elif desc := _describe_file(path, folders[path.parent]):
            tree.append(desc)

    return tree


def _should_ignore(path: Path) -> bool:
    return (path / ".ignore").exists() or path.name == ".ignore"


def _match_filters(path: Path, includes: list[Pattern] | None, excludes: list[Pattern] | None) -> bool:
    as_str = str(path)
    if includes and not any(re.search(pattern, as_str) for pattern in includes):
        return False
    if excludes and any(re.search(pattern, as_str) for pattern in excludes):
        return False
    return True


def _load_dotfile_lines(path: Path) -> list[str]:
    try:
        return [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    except Exception:
        return []


def _is_img(path: Path) -> bool:
    return path.suffix.lower() in {".jpg", ".jpeg", ".png", ".bmp", ".tiff", ".gif"}


def _is_pdf(path: Path) -> bool:
    return path.suffix.lower() == ".pdf"


def _is_valid(path: Path) -> bool:
    return path.is_dir() or _is_pdf(path) or _is_img(path)


def _describe_folder(path: Path) -> dict[str, Any]:
    desc = { "type": "folder",
             "path": path,
             "title": _resolve_title(path),
             "labels": _resolve_labels(path) }

    if (dpi := _resolve_dpi(path)) is not None:
        desc["dpi"] = dpi

    children = list(path.iterdir())
    has_pdf = any(_is_pdf(child) for child in children if child.is_file())
    has_img = any(_is_img(child) for child in children if child.is_file())

    if has_img and not has_pdf:
        desc["only_images"] = True

    return desc


def _describe_file(path: Path, folder: dict[str, Any]) -> dict[str, Any] | None:
    desc = { "path": path }

    if label := folder["labels"].get(path.name):
        desc["label"] = label

    if _is_pdf(path):
        desc["type"] = "pdf"
    elif _is_img(path):
        desc["type"] = "img"
    else:
        return None

    return desc


def _resolve_title(path: Path) -> str:
    dot_title = path / ".title"
    if dot_title.exists():
        try:
            return dot_title.read_text(encoding="utf-8").strip()
        except Exception:
            pass

    return path.name


def _resolve_dpi(folder: Path) -> int | None:
    dot_dpi = folder / ".dpi"
    if dot_dpi.exists():
        try:
            return int(dot_dpi.read_text(encoding="utf-8").strip())
        except Exception:
            pass

    return None


def _resolve_labels(folder: Path) -> dict[str, str]:
    dot_label = folder / ".label"
    labels = {}
    if dot_label.exists():
        try:
            for line in dot_label.read_text(encoding="utf-8").splitlines():
                if "=" in line:
                    key, value = line.split("=", 1)
                    labels[key.strip()] = value.strip()
        except Exception:
            pass

    return labels
