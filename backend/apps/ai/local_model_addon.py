"""The optional local model add-on: Qwen3.5 run by llama.cpp inside TaskFlow, installed from the app.

Nothing else needs to be installed: the official llama.cpp CPU build and the model file are
downloaded into the add-on folder (shared rules in apps.ai.addons), both pinned to an exact
version and checked against their SHA-256. Here:
  <install>/runtime    the llama.cpp release (llama-server and its libraries)
  <install>/model.gguf Qwen3.5-4B, Q4_K_M quantisation
"""
from __future__ import annotations

import platform
import shutil
import tarfile
from pathlib import Path

from django.conf import settings

from apps.ai import addons

ADDON = "local-model"
MODEL_NAME = "Qwen3.5-4B (Q4_K_M)"
# llama.cpp b12001 (ggml-org/llama.cpp release assets, sha256 from the release's own digests).
RUNTIMES = {
    "x86_64": ("https://github.com/ggml-org/llama.cpp/releases/download/b12001/llama-b12001-bin-ubuntu-x64.tar.gz",
               "d93cdded4296627ae295e768789039cd1fd1c217e1444b3500d5faf64792ab56", 22852795),
    "aarch64": ("https://github.com/ggml-org/llama.cpp/releases/download/b12001/llama-b12001-bin-ubuntu-arm64.tar.gz",
                "e9ada1dc60d09604e7d01fb9ba7894b41a791e473ab209814da65be8374aee3a", 18546277),
}
# unsloth/Qwen3.5-4B-GGUF at a fixed commit (Apache-2.0), sha256 from the file's LFS pointer.
MODEL = ("https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/resolve/e87f176479d0855a907a41277aca2f8ee7a09523/Qwen3.5-4B-Q4_K_M.gguf",
         "00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4", 2740937888)
STAGES = {"queued": (0, 0), "download": (0, 92), "unpack": (92, 95), "test": (95, 100)}
STAGE_TEXT = {
    "queued": "Waiting for the worker.",
    "download": "Downloading the model.",
    "unpack": "Unpacking.",
    "test": "Testing the model.",
}


def root() -> Path:
    return Path(settings.LOCAL_MODEL_DIR)


ADDON_SPEC = addons.Addon(ADDON, "The local model", root, STAGES, STAGE_TEXT)


def current_dir() -> Path | None:
    return ADDON_SPEC.current_dir()


def runtime_asset() -> tuple[str, str, int]:
    machine = platform.machine().lower()
    asset = RUNTIMES.get({"amd64": "x86_64", "arm64": "aarch64"}.get(machine, machine))
    if asset is None:
        raise addons.AddonError(f"The local model does not support this processor ({machine}).")
    return asset


def run_install(download_id: int) -> None:
    addons.run_install(ADDON_SPEC, download_id, install_steps)


def install_steps(install: Path, report) -> None:
    runtime_url, runtime_sha, runtime_size = runtime_asset()
    files = [(runtime_url, runtime_sha, runtime_size, "runtime.tar.gz"), (*MODEL, "model.gguf")]
    total = runtime_size + MODEL[2]
    addons.require_space(root(), total + runtime_size * 4 + (1 << 30), "the local model")
    report("download", 0, total)
    downloads = addons.download(files, install / "downloads", lambda done: report("download", done, total),
                                "Downloading the model failed. Check the internet connection.")
    report("unpack", total, total)
    unpack_runtime(downloads[0], install / "runtime")
    shutil.move(str(downloads[1]), str(install / "model.gguf"))
    shutil.rmtree(install / "downloads", ignore_errors=True)
    report("test", total, total)
    from apps.ai.providers import llama_runtime

    try:
        reply = llama_runtime.chat(install, 'Reply with this json and nothing else: {"ok": true}', max_tokens=20)
    except llama_runtime.LlamaRuntimeError as exc:
        raise addons.AddonError(f"The model did not start: {exc}") from None
    if "ok" not in reply:
        raise addons.AddonError("The model started but did not answer correctly.")


def unpack_runtime(archive: Path, target: Path) -> None:
    """Extract the release, keeping only regular files and links inside the target folder."""
    try:
        with tarfile.open(archive) as bundle:
            bundle.extractall(target, filter="data")
    except (tarfile.TarError, OSError):
        raise addons.AddonError("Unpacking the model runtime failed.") from None
    archive.unlink(missing_ok=True)
    if llama_server(target) is None:
        raise addons.AddonError("The model runtime is incomplete.")


def llama_server(runtime: Path) -> Path | None:
    return next((path for path in runtime.rglob("llama-server") if path.is_file()), None)
