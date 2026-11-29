"""Run the local model (apps.ai.local_model_addon) for one request with llama.cpp's own server.

The server is started for each extraction and stopped afterwards, so nothing keeps several GB of
memory while TaskFlow is idle, and removing the add-on never pulls files from under a running
process. Runs are serialised per container (a 4B model needs about 3 GB; two at once would not
fit the worker's memory limit). The server listens on 127.0.0.1 only.
"""
from __future__ import annotations

import fcntl
import os
import socket
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

import requests
from django.conf import settings

START_SECONDS = 180


class LlamaRuntimeError(RuntimeError):
    """Safe to show."""


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _binary(install: Path) -> Path:
    from apps.ai.local_model_addon import llama_server

    binary = llama_server(install / "runtime")
    if binary is None or not (install / "model.gguf").is_file():
        raise LlamaRuntimeError("The local model is not installed.")
    return binary


@contextmanager
def _one_at_a_time(install: Path):
    # Inside the install folder, so removing the add-on removes it too.
    with open(install / "run.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


@contextmanager
def server(install: Path):
    """A llama-server for this install on a free local port; stopped when the block ends."""
    binary = _binary(install)
    port = _free_port()
    threads = str(max(1, min(int(settings.AI_LOCAL_MODEL_THREADS), os.cpu_count() or 1)))
    command = [str(binary), "-m", str(install / "model.gguf"), "--host", "127.0.0.1", "--port", str(port),
               "-c", str(settings.AI_LOCAL_MODEL_CONTEXT), "--threads", threads, "--jinja"]
    env = {**os.environ, "LD_LIBRARY_PATH": str(binary.parent)}
    with open(install / "server.log", "wb") as log:
        process = subprocess.Popen(command, cwd=binary.parent, env=env, stdout=log, stderr=subprocess.STDOUT)
    try:
        url = f"http://127.0.0.1:{port}"
        deadline = time.monotonic() + START_SECONDS
        while True:
            if process.poll() is not None:
                raise LlamaRuntimeError("The local model stopped while starting (often too little memory for Docker).")
            try:
                if requests.get(f"{url}/health", timeout=2).status_code == 200:
                    break
            except requests.RequestException:
                pass
            if time.monotonic() > deadline:
                raise LlamaRuntimeError("The local model took too long to start.")
            time.sleep(0.5)
        yield url
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()


def chat(install: Path, prompt: str, *, max_tokens: int, temperature: float = 0.0, timeout: int = 300) -> str:
    """One chat completion from the local model, thinking disabled, with a JSON-only reply."""
    body = {
        "messages": [{"role": "user", "content": prompt}],
        "response_format": {"type": "json_object"},
        "chat_template_kwargs": {"enable_thinking": False},
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    _binary(install)
    with _one_at_a_time(install), server(install) as url:
        try:
            response = requests.post(f"{url}/v1/chat/completions", json=body, timeout=(5, timeout))
        except requests.RequestException:
            raise LlamaRuntimeError("The local model stopped answering.") from None
    if not response.ok:
        raise LlamaRuntimeError(f"The local model failed (HTTP {response.status_code}).")
    try:
        content = response.json()["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError):
        raise LlamaRuntimeError("The local model returned an invalid response.") from None
    if not isinstance(content, str):
        raise LlamaRuntimeError("The local model returned no text.")
    return content.strip()
