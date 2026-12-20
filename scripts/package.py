"""Build DeckSwitch frontend and package release/DeckSwitch.zip with POSIX paths."""

from __future__ import annotations

import os
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RELEASE_DIR = ROOT / "release"
ZIP_PATH = RELEASE_DIR / "DeckSwitch.zip"
PLUGIN_FOLDER = "DeckSwitch"

INCLUDE_FILES = [
    "plugin.json",
    "package.json",
    "main.py",
    "LICENSE",
    "README.md",
]

INCLUDE_DIRS = [
    "dist",
    "py_modules",
]


def run_build() -> None:
    npm_cmd = "npm.cmd" if os.name == "nt" else "npm"
    print(f"[package] Building frontend via {npm_cmd} run build ...")
    subprocess.run([npm_cmd, "run", "build"], cwd=ROOT, check=True)


def create_zip() -> Path:
    RELEASE_DIR.mkdir(parents=True, exist_ok=True)
    if ZIP_PATH.exists():
        ZIP_PATH.unlink()

    dist_index = ROOT / "dist" / "index.js"
    if not dist_index.is_file():
        raise FileNotFoundError(f"Expected build output missing: {dist_index}")

    with zipfile.ZipFile(ZIP_PATH, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel in INCLUDE_FILES:
            src = ROOT / rel
            if not src.is_file():
                continue
            arcname = f"{PLUGIN_FOLDER}/{rel}".replace("\\", "/")
            zf.write(src, arcname)

        for rel_dir in INCLUDE_DIRS:
            src_dir = ROOT / rel_dir
            if not src_dir.is_dir():
                continue
            for file_path in sorted(src_dir.rglob("*")):
                if not file_path.is_file():
                    continue
                if "__pycache__" in file_path.parts or file_path.suffix in (".pyc", ".map"):
                    continue
                rel = file_path.relative_to(ROOT).as_posix()
                arcname = f"{PLUGIN_FOLDER}/{rel}"
                zf.write(file_path, arcname)

    size_kb = ZIP_PATH.stat().st_size / 1024
    print(f"[package] Created {ZIP_PATH} ({size_kb:.1f} KB)")
    return ZIP_PATH


def main() -> int:
    skip_build = "--skip-build" in sys.argv
    if not skip_build:
        run_build()
    create_zip()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
