#!/usr/bin/env python3
"""
organizer.py - Sort a cluttered directory (e.g. Downloads) into category folders.

Usage:
    python organizer.py                      # organize ~/Downloads
    python organizer.py /path/to/folder      # organize a specific folder
    python organizer.py --dry-run            # preview only, move nothing
    python organizer.py --recursive          # also pull files out of subfolders
    python organizer.py --log-file my.log    # custom log file location
"""

import argparse
import logging
import os
import shutil
import sys
from collections import Counter
from pathlib import Path

# --------------------------------------------------------------------------
# Extension -> category mapping
# --------------------------------------------------------------------------
CATEGORIES = {
    "Documents": [".pdf", ".doc", ".docx", ".txt", ".rtf", ".odt", ".xls",
                  ".xlsx", ".csv", ".ppt", ".pptx", ".md", ".epub"],
    "Images":    [".jpg", ".jpeg", ".png", ".gif", ".bmp", ".svg", ".webp",
                  ".tiff", ".ico", ".heic"],
    "Videos":    [".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm"],
    "Archives":  [".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz"],
    "Code":      [".py", ".js", ".ts", ".html", ".css", ".java", ".c", ".cpp",
                  ".h", ".cs", ".go", ".rs", ".php", ".sh", ".json", ".xml",
                  ".yml", ".yaml", ".sql", ".ipynb"],
}

# Flattened {'.pdf': 'Documents', '.jpg': 'Images', ...} lookup
EXTENSION_MAP = {ext: cat for cat, exts in CATEGORIES.items() for ext in exts}

LOG_NAME = "organizer.log"
logger = logging.getLogger("organizer")


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def setup_logging(log_file: Path) -> None:
    """Log to the console and to a file."""
    logger.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s | %(levelname)-7s | %(message)s",
                            datefmt="%Y-%m-%d %H:%M:%S")
    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(fmt)
    logger.addHandler(console)
    try:
        fh = logging.FileHandler(log_file, encoding="utf-8")
        fh.setFormatter(fmt)
        logger.addHandler(fh)
    except OSError as exc:
        logger.warning("Could not open log file %s (%s); console only.", log_file, exc)


def unique_destination(dest: Path) -> Path:
    """Return a non-colliding path: report.pdf -> report (1).pdf -> report (2).pdf"""
    if not dest.exists():
        return dest
    counter = 1
    while True:
        candidate = dest.with_name(f"{dest.stem} ({counter}){dest.suffix}")
        if not candidate.exists():
            return candidate
        counter += 1


def iter_files(directory: Path, recursive: bool, skip_dirs: set):
    """
    Yield file paths using os.scandir(). When recursive, descend into
    subfolders except the category folders we created ourselves.
    """
    try:
        with os.scandir(directory) as it:
            entries = list(it)
    except PermissionError:
        logger.error("Permission denied reading directory: %s", directory)
        return
    except OSError as exc:
        logger.error("Cannot read directory %s: %s", directory, exc)
        return

    for entry in entries:
        try:
            if entry.is_symlink():
                continue  # never follow or move symlinks
            if entry.is_file():
                yield Path(entry.path)
            elif recursive and entry.is_dir() and entry.name not in skip_dirs:
                yield from iter_files(Path(entry.path), recursive, set())
        except OSError as exc:
            logger.error("Cannot inspect %s: %s", entry.path, exc)


# --------------------------------------------------------------------------
# Core logic
# --------------------------------------------------------------------------
def organize(target: Path, recursive: bool = False, dry_run: bool = False) -> dict:
    stats = {"moved": 0, "renamed": 0, "skipped": 0, "errors": 0,
             "by_category": Counter()}
    category_dirs = set(CATEGORIES)
    script_name = Path(__file__).name

    # In non-recursive mode skip_dirs is irrelevant (we don't descend).
    # In recursive mode only the top level excludes category folders.
    for src in iter_files(target, recursive, skip_dirs=category_dirs):
        # Ignore hidden files, the log, and this script itself
        if src.name.startswith(".") or src.name in (LOG_NAME, script_name):
            stats["skipped"] += 1
            continue

        category = EXTENSION_MAP.get(src.suffix.lower())
        if category is None:
            logger.info("SKIP   %s (unrecognized extension '%s')", src.name, src.suffix)
            stats["skipped"] += 1
            continue

        dest_dir = target / category
        # Already in the right place
        if src.parent == dest_dir:
            stats["skipped"] += 1
            continue

        try:
            if not dry_run:
                dest_dir.mkdir(exist_ok=True)  # create category folder on demand
            dest = unique_destination(dest_dir / src.name)
            renamed = dest.name != src.name

            if dry_run:
                logger.info("DRYRUN %s -> %s/%s", src.name, category, dest.name)
            else:
                shutil.move(str(src), str(dest))
                logger.info("MOVED  %s -> %s/%s", src.name, category, dest.name)

            stats["moved"] += 1
            stats["by_category"][category] += 1
            if renamed:
                stats["renamed"] += 1
                logger.info("       (renamed to avoid collision)")

        except PermissionError:
            logger.error("PERMISSION DENIED moving %s (file locked or read-only?)", src)
            stats["errors"] += 1
        except FileExistsError:
            logger.error("COLLISION could not be resolved for %s", src)
            stats["errors"] += 1
        except shutil.Error as exc:
            logger.error("shutil error moving %s: %s", src, exc)
            stats["errors"] += 1
        except OSError as exc:
            logger.error("OS error moving %s: %s", src, exc)
            stats["errors"] += 1

    return stats


def print_summary(stats: dict, target: Path, dry_run: bool) -> None:
    verb = "would be relocated" if dry_run else "relocated"
    line = "=" * 46
    logger.info(line)
    logger.info(" EXECUTION SUMMARY%s", "  (DRY RUN)" if dry_run else "")
    logger.info(line)
    logger.info(" Directory            : %s", target)
    logger.info(" Total files %-9s: %d", verb, stats["moved"])
    for cat in CATEGORIES:
        if stats["by_category"][cat]:
            logger.info("   - %-17s: %d", cat, stats["by_category"][cat])
    logger.info(" Renamed (collisions) : %d", stats["renamed"])
    logger.info(" Skipped              : %d", stats["skipped"])
    logger.info(" Errors               : %d", stats["errors"])
    logger.info(line)


def main() -> int:
    parser = argparse.ArgumentParser(description="Organize a directory into category folders.")
    parser.add_argument("directory", nargs="?", default=str(Path.home() / "Downloads"),
                        help="Directory to organize (default: ~/Downloads)")
    parser.add_argument("-r", "--recursive", action="store_true",
                        help="Also organize files found inside subfolders")
    parser.add_argument("-n", "--dry-run", action="store_true",
                        help="Show what would happen without moving anything")
    parser.add_argument("--log-file", default=None,
                        help=f"Log file path (default: <directory>/{LOG_NAME})")
    args = parser.parse_args()

    target = Path(args.directory).expanduser().resolve()
    if not target.is_dir():
        print(f"Error: '{target}' is not a valid directory.", file=sys.stderr)
        return 1

    log_file = Path(args.log_file) if args.log_file else target / LOG_NAME
    setup_logging(log_file)

    logger.info("Organizing: %s%s", target, " [dry run]" if args.dry_run else "")
    stats = organize(target, recursive=args.recursive, dry_run=args.dry_run)
    print_summary(stats, target, args.dry_run)
    return 0 if stats["errors"] == 0 else 2


if __name__ == "__main__":
    sys.exit(main())
