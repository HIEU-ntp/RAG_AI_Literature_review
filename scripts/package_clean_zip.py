from __future__ import annotations

import argparse
import os
import sys
import zipfile
from pathlib import Path

DEFAULT_EXCLUDE_DIRS = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    "node_modules",
    ".pytest_cache",
    ".mypy_cache",
    "dist",
    "build",
    ".ai-log",
    ".vite",
}

DEFAULT_EXCLUDE_SUFFIXES = (
    ".pyc",
    ".pyo",
    ".db",
    ".sqlite",
    ".sqlite3",
)

DEFAULT_EXCLUDE_FILES = {
    ".env",
    ".env.local",
    ".env.production",
    ".DS_Store",
    "firebase-sa-key.json",
    "server.log",
    "research_rag.db",
}


def should_skip(rel: str, name: str, is_dir: bool) -> bool:
    parts = Path(rel).parts
    if name in DEFAULT_EXCLUDE_DIRS and is_dir:
        return True
    if any(p in DEFAULT_EXCLUDE_DIRS for p in parts):
        return True
    lower = name.lower()
    if any(lower.endswith(s) for s in DEFAULT_EXCLUDE_SUFFIXES):
        return True
    if name in DEFAULT_EXCLUDE_FILES or name.startswith(".env."):
        return True
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description="Package project tree into a clean zip.")
    parser.add_argument("source", type=Path, help="Project root directory")
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="Output zip path (default: parent of source / <source.name>-clean.zip)",
    )
    args = parser.parse_args()
    root: Path = args.source.resolve()
    if not root.is_dir():
        print(f"Not a directory: {root}", file=sys.stderr)
        return 1
    out = args.output or (root.parent / f"{root.name}-clean.zip")
    out = out.resolve()

    count = 0
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for dirpath, dirnames, filenames in os.walk(root):
            rel_dir = os.path.relpath(dirpath, root)
            base = os.path.basename(dirpath)
            if rel_dir != "." and should_skip(rel_dir, base, True):
                dirnames[:] = []
                continue
            dirnames[:] = [d for d in dirnames if not should_skip(os.path.join(rel_dir, d), d, True)]
            for fn in filenames:
                full = Path(dirpath) / fn
                rel = os.path.relpath(full, root)
                if should_skip(rel, fn, False):
                    continue
                zf.write(full, arcname=str(Path(root.name) / rel))
                count += 1
    print(f"Wrote {count} files to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
