"""Build the ready-to-run package with a private Windows Python inside (≈28 MB zipped).

Downloads a pinned python-build-standalone release for Windows x64, checks its
SHA-256, and unpacks the app's dependency wheels into it. Nothing is executed
with that Python, so the build also works on macOS or Linux.

    python scripts/build_full.py
"""
import hashlib
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from common import DIST, ROOT, SRC, VERSION, make_zip, stage

PBS_TAG = "20261208"
PY_VERSION = "3.11.18"
ARCHIVE = f"cpython-{PY_VERSION}+{PBS_TAG}-x86_64-pc-windows-msvc-install_only.tar.gz"
BASE_URL = f"https://github.com/astral-sh/python-build-standalone/releases/download/{PBS_TAG}/"
CACHE = ROOT / "build" / "cache"
# Parts of the Python install the app never uses.
STRIP = ["include", "libs", "Scripts", "Lib/test", "Lib/idlelib", "Lib/lib2to3", "Lib/ensurepip",
         "Lib/site-packages/pip", "Lib/site-packages/setuptools", "Lib/site-packages/_distutils_hack",
         "Lib/site-packages/pip-*.dist-info", "Lib/site-packages/setuptools-*.dist-info",
         "Lib/site-packages/distutils-precedence.pth", "tcl/nmake", "tcl/tix8.4.3",
         "*.pdb", "DLLs/*.pdb", "DLLs/*.lib", "tcl/*.lib", "tcl/*.sh"]   # debug symbols, link libraries


def download(name):
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / name
    if not path.exists():
        url = BASE_URL + name.replace("+", "%2B")
        print("downloading", url)
        with urllib.request.urlopen(url, timeout=120) as response, open(path.with_suffix(".part"), "wb") as out:
            shutil.copyfileobj(response, out)
        path.with_suffix(".part").rename(path)
    return path


def expected_hash():
    CACHE.mkdir(parents=True, exist_ok=True)
    sums = CACHE / f"SHA256SUMS-{PBS_TAG}"
    if not sums.exists():
        with urllib.request.urlopen(BASE_URL + "SHA256SUMS", timeout=60) as response:
            sums.write_bytes(response.read())
    for line in sums.read_text().splitlines():
        digest, _, name = line.partition("  ")
        if name.strip() == ARCHIVE:
            return digest.strip()
    sys.exit(f"{ARCHIVE} is not listed in SHA256SUMS")


def unpack_python(target):
    archive = download(ARCHIVE)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    if digest != expected_hash():
        archive.unlink()
        sys.exit("checksum mismatch for the Python download; deleted it, please run again")
    with tarfile.open(archive) as tar, tempfile.TemporaryDirectory() as tmp:
        if hasattr(tarfile, "data_filter"):
            tar.extractall(tmp, filter="data")
        else:  # Python older than 3.11.4
            tar.extractall(tmp)
        shutil.move(str(Path(tmp) / "python"), str(target / "python"))
    for pattern in STRIP:
        for path in (target / "python").glob(pattern):
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink()


def add_wheels(target):
    site = target / "python" / "Lib" / "site-packages"
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run([sys.executable, "-m", "pip", "download", "--disable-pip-version-check", "-q",
                        "--only-binary=:all:", "--platform", "win_amd64",
                        "--python-version", PY_VERSION.rsplit(".", 1)[0], "--implementation", "cp",
                        "-r", str(SRC / "requirements.txt"), "-d", tmp], check=True)
        for wheel in sorted(Path(tmp).glob("*.whl")):
            print("adding", wheel.name)
            with zipfile.ZipFile(wheel) as archive:
                archive.extractall(site)


if __name__ == "__main__":
    folder = stage("full")
    unpack_python(folder)
    add_wheels(folder)
    shutil.copy2(ROOT / "packaging" / "THIRD-PARTY-NOTICES.txt", folder / "THIRD-PARTY-NOTICES.txt")
    make_zip(folder, DIST / f"jp-zh-captions-{VERSION}-windows-x64-full.zip")
