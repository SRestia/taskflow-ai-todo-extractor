"""The optional local OCR add-on (EasyOCR + PaddleOCR, CPU-only PyTorch), installed from the app.

The install, rollback and progress rules are shared with the local model (apps.ai.addons). Here:
  <install>/venv       a virtualenv over the app's own packages, holding only what OCR adds
  <install>/models     EasyOCR and PaddleX model files
  <install>/wheels     the downloads, deleted once installed
"""
from __future__ import annotations

import importlib
import os
import shutil
import site
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import unquote, urlsplit

import requests  # noqa: F401 - tests replace requests.get for the downloads
from django.conf import settings

from apps.ai import addons

ADDON = "local-ocr"
STALE_SECONDS = addons.STALE_SECONDS
STAGES = {"queued": (0, 0), "resolve": (0, 3), "download": (3, 75), "install": (75, 85), "models": (85, 97), "test": (97, 100)}
STAGE_TEXT = {
    "queued": "Waiting for the worker.",
    "resolve": "Working out which packages to download.",
    "download": "Downloading packages.",
    "install": "Installing packages.",
    "models": "Downloading the recognition models.",
    "test": "Testing the installation.",
}
OcrInstallError = addons.AddonError


def root() -> Path:
    return Path(settings.OCR_ADDON_DIR)


ADDON_SPEC = addons.Addon(ADDON, "Local OCR", root, STAGES, STAGE_TEXT)


def current_dir() -> Path | None:
    return ADDON_SPEC.current_dir()


def installed_size() -> int:
    return ADDON_SPEC.installed_size()


def stage_percent(stage: str, completed: int, total: int) -> int:
    return ADDON_SPEC.stage_percent(stage, completed, total)


def uninstall() -> None:
    ADDON_SPEC.uninstall()


def remove_orphans() -> None:
    ADDON_SPEC.remove_orphans()


def site_packages(install: Path) -> Path:
    return install / "venv" / "lib" / f"python{sys.version_info.major}.{sys.version_info.minor}" / "site-packages"


def activate() -> bool:
    """Make the installed add-on importable in this process; False when none is installed.

    Its folder is appended to sys.path, so the app's own packages keep priority, and the model
    folders are set before EasyOCR or PaddleOCR is first imported (both read them on import).
    """
    importlib.invalidate_caches()
    install = current_dir()
    if install is None:
        return False
    path = str(site_packages(install))
    if path not in sys.path:
        site.addsitedir(path)
    os.environ.update(model_env(install))
    return True


def run_install(download_id: int) -> None:
    addons.run_install(ADDON_SPEC, download_id, install_steps)


def install_steps(install: Path, report) -> None:
    report("resolve")
    python = make_venv(install)
    files = resolve(python, install)
    total = sum(size for _, _, size in files)
    # Room for the downloads, the unpacked packages and the models.
    addons.require_space(root(), total * 3 + (1 << 30), "local OCR")
    report("download", 0, total)
    wheels = download(files, install / "wheels", lambda done: report("download", done, total))
    report("install", total, total)
    run_step(python, ["-m", "pip", "install", "--no-deps", "--no-index", "--no-warn-script-location", *map(str, wheels)],
             "Installing the packages failed.", lambda: report("install", total, total))
    report("models", total, total)
    run_step(python, ["-c", warm_up_code()], "Downloading the recognition models failed.",
             lambda: report("models", total, total), env=model_env(install))
    report("test", total, total)
    run_step(python, ["-c", "import easyocr, paddleocr, onnxruntime, torch"], "The installed OCR did not start.",
             lambda: report("test", total, total), env=model_env(install))
    shutil.rmtree(install / "wheels", ignore_errors=True)


def make_venv(install: Path) -> Path:
    venv = install / "venv"
    run_step(Path(sys.executable), ["-m", "venv", "--system-site-packages", str(venv)], "Preparing the install folder failed.")
    return venv / "bin" / "python"


def resolve(python: Path, install: Path) -> list[tuple[str, str, int]]:
    """(url, sha256, size) of every wheel OCR needs beyond the app's own packages."""
    import json

    report = install / "resolve.json"
    requirements = Path(settings.BASE_DIR) / "requirements-ocr.txt"
    run_step(python, ["-m", "pip", "install", "--dry-run", "--quiet", "--only-binary=:all:", "--report", str(report),
                      "-r", str(requirements)], "Working out the packages failed. Check the internet connection.")
    try:
        items = json.loads(report.read_text(encoding="utf-8"))["install"]
        wanted = []
        for item in items:
            info = item["download_info"]
            archive = info.get("archive_info") or {}
            digest = (archive.get("hashes") or {}).get("sha256") or str(archive.get("hash", "")).removeprefix("sha256=")
            wanted.append((info["url"], digest))
    except (OSError, ValueError, KeyError, TypeError):
        raise OcrInstallError("Working out the packages failed.") from None
    # Sizes give the download its total; asking for them in parallel keeps this step short.
    with ThreadPoolExecutor(max_workers=8) as pool:
        sizes = list(pool.map(addons.remote_size, [url for url, _ in wanted]))
    return [(url, digest, size) for (url, digest), size in zip(wanted, sizes)]


def download(files: list[tuple[str, str, int]], folder: Path, progress) -> list[Path]:
    named = [(url, digest, size, unquote(urlsplit(url).path.rsplit("/", 1)[-1])) for url, digest, size in files]
    return addons.download(named, folder, progress, "Downloading the packages failed. Check the internet connection.")


def run_step(python: Path, args: list[str], failure: str, heartbeat=None, env: dict | None = None) -> None:
    addons.run_step([python, *args], failure, ADDON_SPEC.log(), heartbeat, env)


def model_env(install: Path) -> dict:
    # PaddleX 3 reads PADDLE_PDX_CACHE_HOME (it would otherwise use ~/.paddlex, outside the add-on folder).
    paddle = str(install / "models" / "paddlex")
    return {"EASYOCR_MODULE_PATH": str(install / "models" / "easyocr"), "PADDLE_PDX_CACHE_HOME": paddle, "PADDLEX_HOME": paddle}


def warm_up_code() -> str:
    """Load both readers once, which downloads their models into the install folder."""
    langs = list(settings.AI_EASYOCR_LANGS) or ["en"]
    return (
        "import easyocr; easyocr.Reader(%r, gpu=False, verbose=False)\n"
        "from paddleocr import PaddleOCR\n"
        "PaddleOCR(lang=%r, ocr_version=%r, device='cpu', engine=%r, use_doc_orientation_classify=False,"
        " use_doc_unwarping=False, use_textline_orientation=False)\n"
    ) % (langs, settings.AI_PADDLEOCR_LANG, settings.AI_PADDLEOCR_MODEL, settings.AI_PADDLEOCR_ENGINE)
