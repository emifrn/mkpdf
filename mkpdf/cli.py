#!/usr/bin/env python3

"""
mkpdf: Merge PDF and image files into a single PDF with outline structure based on folders.

Folder conventions (dotfiles):
  .title   → Custom name for this folder in the PDF outline (plain text)
  .ignore  → If present, skip this folder and all its content (folders only; use -x for files)
  .order   → List of filenames or subfolders in custom order (one per line)
  .label   → Optional label overrides for leaf files (key = value format)
  .dpi     → Optional DPI override for this folder's images (e.g., 150 or 300)

Examples:
  mkpdf my_docs/ -o my_docs.pdf
  mkpdf services/ -o service.pdf -x 'temp' -i 'cars'

"""

import argparse
import sys
from pathlib import Path
from .walker import select_paths, build_tree_description
from .merger import merge, clear_temp_files, add_metadata
from rich.console import Console


VERSION = "1.1.0"

QUALITY_DPI = {"low": 150, "medium": 300, "high": 600}


def main():
    epilog = """
DOT-FILE CONTROLS:
  Place these special files inside folders to customize behavior:

  .title              Custom name for this folder in the PDF outline (plain text)
  .order              List filenames/folders in custom order (one per line);
                      unlisted entries follow alphabetically
  .label              Override labels for files (format: filename.pdf = Custom Label)
  .ignore             Skip this folder entirely (just create empty file; folders
                      only — exclude single files with -x)
  .dpi                Override DPI for images in this folder (e.g., 300)

EXAMPLES:
  # Basic merge of a folder
  mkpdf my_documents/ -o output.pdf

  # Merge only 2023 folders, exclude 'temp' folders
  mkpdf records/ -i '2023' -x 'temp' -o archive.pdf

  # High quality image conversion with A4 pages
  mkpdf scans/ --page a4 -q high -o scans.pdf

  # Pretty labels and metadata
  mkpdf notes/ -p -t "Study Notes" -a "Your Name" -o notes.pdf

  # Preview what would be merged without creating output
  mkpdf reports/ --dry-run

WORKFLOW TIPS:
  - Use .order files to control exact ordering of chapters/sections
  - Use .label files to give friendly names to scanned files
  - Use -p flag to auto-capitalize and clean up filenames
  - Combine -i and -x for powerful filtering (regex; -i selects files,
    -x prunes files and folders)
  - Quality presets: low=150dpi, medium=300dpi, high=600dpi
  - Default (no -q/--dpi): page canvas fits each image, never downsampling
"""
    parser = argparse.ArgumentParser(
        description="Merge folders of PDFs and images into a single structured PDF.",
        epilog=epilog,
        formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("root", nargs="?", type=Path, help="Root folder to process")
    parser.add_argument("-o", metavar="FILE", type=Path, default="output.pdf", help="Output PDF file, default: output.pdf")
    parser.add_argument("--dry-run", action="store_true", help="Show what would be merged without creating output")
    parser.add_argument("--log", metavar="FILE", type=Path, help="Save output messages to this log file")
    parser.add_argument("--version", action="store_true", help="Show version and exit")

    filter_group = parser.add_argument_group("Input folder and files filter options")
    filter_group.add_argument("-i", metavar="REXP", action="append", help="Include files whose relative path matches a regular expression (can repeat)")
    filter_group.add_argument("-x", metavar="REXP", action="append", help="Exclude files/folders matching a regular expression (can repeat)")

    format_group = parser.add_argument_group("PDF page and outline format options")
    format_group.add_argument("-p", action="store_true", default=False, help="Replace underscores and capitalize labels")
    format_group.add_argument("-q", choices=["low", "medium", "high"], help="Select image quality (default: fit page to image without downsampling)")
    format_group.add_argument("--dpi", type=int, help="Select DPI resolution (overrides -q)")
    format_group.add_argument("--page", choices=["letter", "a4", "none"], default="letter", help="Set image page size: 'letter' or 'a4' (default 'letter')")

    meta_group = parser.add_argument_group("PDF metadata options")
    meta_group.add_argument("-t", "--title", metavar="STR", help="Set the PDF title")
    meta_group.add_argument("-a", "--author", metavar="STR", help="Set the PDF author")
    meta_group.add_argument("-s", "--subject", metavar="STR", help="Set the PDF subject")
    meta_group.add_argument("-k", "--keywords", metavar="STR", help="Set the PDF keywords (comma-separated)")

    args = parser.parse_args()

    log_file = None
    if args.log:
        log_file = open(args.log, "w", encoding="utf-8")
        console = Console(file=log_file, force_terminal=False)
    else:
        console = Console()

    try:
        if args.version:
            console.print(f"[dim]mkpdf v{VERSION}[/]")
            return

        if args.root is None:
            parser.error("the following arguments are required: root")
            return

        output_path = args.o
        if output_path.suffix.lower() != ".pdf":
            output_path = output_path.with_suffix(".pdf")

        if args.dry_run:
            console.print("[cyan][i] Dry run mode. The following files/folders would be processed:[/]")
            files, skipped = select_paths(args.root, includes=args.i, excludes=args.x, output=output_path)
            for f in files:
                console.print(f"[dim]  - {f}[/]")
            for f in skipped:
                console.print(f"[yellow][!] Skipping unsupported file: {f} (convert to PDF first)[/]")
            return

        files, skipped = select_paths(args.root, includes=args.i, excludes=args.x, output=output_path)
        for f in skipped:
            console.print(f"[yellow][!] Skipping unsupported file: {f} (convert to PDF first)[/]")

        if not any(not f.is_dir() for f in files):
            console.print("[red][!] Nothing to merge: no supported files selected.[/]")
            sys.exit(1)

        tree = build_tree_description(files)

        # No -q/--dpi: page canvas adapts to each image so scans are never
        # downsampled (see merger.MIN_DPI for the floor).
        dpi = args.dpi or (QUALITY_DPI[args.q] if args.q else None)
        merger, tempfiles, failures = merge(tree, console=console, pretty_labels=args.p, page_size=args.page, dpi=dpi)
        try:
            add_metadata(merger,
                         title=args.title or args.root.name,
                         author=args.author,
                         subject=args.subject,
                         keywords=args.keywords,
                         creator=f"mkpdf {VERSION}")

            with open(output_path, "wb") as f:
                merger.write(f)
        finally:
            clear_temp_files(tempfiles, console=console)

        console.print(f"[green][✓] PDF successfully written to: {output_path}[/]")

        if failures:
            console.print(f"[red][!] {failures} file(s) failed to merge — the output is missing pages.[/]")
            sys.exit(1)

    finally:
        if log_file:
            log_file.close()


if __name__ == "__main__":
    main()
