"""Build the small package without Python (≈20 KB).

The user needs Python 3.11+ (with the py launcher and Tcl/Tk) on Windows; the
launcher creates a private .venv and installs requirements on first run.

    python scripts/build_lite.py
"""
from common import DIST, VERSION, make_zip, stage

if __name__ == "__main__":
    folder = stage("lite")
    make_zip(folder, DIST / f"jp-zh-captions-{VERSION}-windows-lite.zip")
