from mkpdf.walker import select_paths, build_tree_description


def names(paths):
    return [p.name for p in paths]


# --- fix 1: -i selects files; folders are walked regardless -----------------

def test_include_selects_files_without_matching_root(tmp_path, make_pdf):
    (tmp_path / "2023").mkdir()
    (tmp_path / "temp").mkdir()
    make_pdf(tmp_path / "2023" / "a.pdf")
    make_pdf(tmp_path / "temp" / "b.pdf")

    files, _ = select_paths(tmp_path, includes=["2023"])

    assert "a.pdf" in names(files)
    assert "b.pdf" not in names(files)


def test_include_matches_file_directly_under_root(tmp_path, make_pdf):
    make_pdf(tmp_path / "wanted.pdf")
    make_pdf(tmp_path / "other.pdf")

    files, _ = select_paths(tmp_path, includes=[r"wanted"])

    assert names(files) == [tmp_path.name, "wanted.pdf"]


def test_folders_without_selected_files_are_pruned(tmp_path, make_pdf):
    (tmp_path / "full").mkdir()
    (tmp_path / "empty").mkdir()
    make_pdf(tmp_path / "full" / "a.pdf")

    files, _ = select_paths(tmp_path)

    assert "full" in names(files)
    assert "empty" not in names(files)


def test_exclude_still_prunes_folders(tmp_path, make_pdf):
    (tmp_path / "keep").mkdir()
    (tmp_path / "drop").mkdir()
    make_pdf(tmp_path / "keep" / "a.pdf")
    make_pdf(tmp_path / "drop" / "b.pdf")

    files, _ = select_paths(tmp_path, excludes=["drop"])

    assert "a.pdf" in names(files)
    assert "b.pdf" not in names(files)


# --- fix 2: partial .order is deterministic ---------------------------------

def test_partial_order_listed_first_rest_alphabetical(tmp_path, make_pdf):
    for name in ("alpha.pdf", "beta.pdf", "gamma.pdf", "delta.pdf"):
        make_pdf(tmp_path / name)
    (tmp_path / ".order").write_text("beta.pdf\n")

    files, _ = select_paths(tmp_path)

    assert names(files)[1:] == ["beta.pdf", "alpha.pdf", "delta.pdf", "gamma.pdf"]


def test_full_order_respected(tmp_path, make_pdf):
    for name in ("a.pdf", "b.pdf", "c.pdf"):
        make_pdf(tmp_path / name)
    (tmp_path / ".order").write_text("c.pdf\na.pdf\nb.pdf\n")

    files, _ = select_paths(tmp_path)

    assert names(files)[1:] == ["c.pdf", "a.pdf", "b.pdf"]


# --- fix 5: previous output is never an input --------------------------------

def test_output_file_excluded_from_selection(tmp_path, make_pdf):
    make_pdf(tmp_path / "page.pdf")
    make_pdf(tmp_path / "out.pdf")

    files, _ = select_paths(tmp_path, output=tmp_path / "out.pdf")

    assert "page.pdf" in names(files)
    assert "out.pdf" not in names(files)


# --- fix 7: .dpi dotfile ------------------------------------------------------

def test_dpi_dotfile_resolved(tmp_path, make_img):
    make_img(tmp_path / "scan.jpg")
    (tmp_path / ".dpi").write_text("300\n")

    files, _ = select_paths(tmp_path)
    tree = build_tree_description(files)

    folder = next(x for x in tree if x["type"] == "folder")
    assert folder["dpi"] == 300


def test_invalid_dpi_dotfile_ignored(tmp_path, make_img):
    make_img(tmp_path / "scan.jpg")
    (tmp_path / ".dpi").write_text("not-a-number\n")

    files, _ = select_paths(tmp_path)
    tree = build_tree_description(files)

    folder = next(x for x in tree if x["type"] == "folder")
    assert "dpi" not in folder


# --- regression: .ignore still skips folders ---------------------------------

def test_ignore_folder(tmp_path, make_pdf):
    (tmp_path / "secret").mkdir()
    make_pdf(tmp_path / "secret" / "a.pdf")
    (tmp_path / "secret" / ".ignore").touch()
    make_pdf(tmp_path / "b.pdf")

    files, _ = select_paths(tmp_path)

    assert "a.pdf" not in names(files)
    assert "b.pdf" in names(files)
