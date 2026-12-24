"""Shared helpers for the two build scripts. Standard library only; runs on Windows, macOS or Linux."""
import os
import shutil
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
PACKAGING = ROOT / "packaging"
DIST = ROOT / "dist"
APP_DIR = "JpZhCaptions"   # top-level folder inside the zip
VERSION = "0.4.0"

APP_FILES = ["app.py", "board.py", "livecaptions.py", "segmenter.py", "translator.py", "credentials.py",
             "view.py", "transcript.py", "requirements.txt"]


def stage(name):
    """Create dist/<name>/JpZhCaptions with the app files and launcher; return that folder."""
    target = DIST / name / APP_DIR
    if target.parent.exists():
        shutil.rmtree(target.parent)
    target.mkdir(parents=True)
    for file in APP_FILES:
        shutil.copy2(SRC / file, target / file)
    shutil.copy2(PACKAGING / "start.cmd", target / "开始字幕.cmd")
    shutil.copy2(PACKAGING / "使用说明.txt", target / "使用说明.txt")
    shutil.copy2(ROOT / "LICENSE", target / "LICENSE.txt")
    return target


def make_zip(folder, zip_path):
    """Zip folder (keeping its name as the top-level entry). Skips caches and macOS clutter."""
    zip_path.unlink(missing_ok=True)
    count = 0
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for root, dirs, files in os.walk(folder):
            # Keep the stdlib's precompiled files (faster start); drop any of our own.
            inside_python = "python" in Path(root).relative_to(folder).parts
            dirs[:] = sorted(d for d in dirs if d != "__pycache__" or inside_python)
            for file in sorted(files):
                if file == ".DS_Store":
                    continue
                path = Path(root) / file
                archive.write(path, path.relative_to(folder.parent).as_posix())
                count += 1
    size = zip_path.stat().st_size / 1024 / 1024
    print(f"{zip_path.relative_to(ROOT)}  {count} files, {size:.1f} MB")
