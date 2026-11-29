"""The local model add-on: one-click install of llama.cpp and Qwen3.5, clean rollback, removal, and running it."""
import io
import json
import stat
import sys
import tarfile
import textwrap
from unittest.mock import patch

import pytest

from apps.ai import addons, local_model_addon
from apps.ai.models import DownloadStatus, LocalModelDownload, UserAISettings
from apps.ai.providers import llama_runtime

# A stand-in llama-server: answers /health and one chat completion, like the real one.
FAKE_SERVER = textwrap.dedent('''\
    #!{python}
    import json, sys
    from http.server import BaseHTTPRequestHandler, HTTPServer
    port = int(sys.argv[sys.argv.index("--port") + 1])
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200 if self.path == "/health" else 404); self.end_headers()
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            assert body["chat_template_kwargs"] == {{"enable_thinking": False}}
            reply = json.dumps({{"choices": [{{"message": {{"content": '{{"ok": true}}'}}}}]}}).encode()
            self.send_response(200); self.send_header("Content-Length", str(len(reply))); self.end_headers(); self.wfile.write(reply)
        def log_message(self, *args):
            pass
    HTTPServer(("127.0.0.1", port), Handler).serve_forever()
''').format(python=sys.executable)


@pytest.fixture
def local(settings, tmp_path, monkeypatch):
    monkeypatch.setattr(addons, "require_space", lambda *args: None)  # The real model needs ~4 GB free.
    settings.AI_LOCAL_MODEL_ENABLED = True
    settings.LOCAL_MODEL_DIR = str(tmp_path / "local-model")
    settings.AI_LOCAL_MODEL_THREADS = 2
    settings.AI_LOCAL_MODEL_CONTEXT = 2048
    return tmp_path / "local-model"


def runtime_tarball() -> bytes:
    data = FAKE_SERVER.encode()
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as bundle:
        info = tarfile.TarInfo("llama-b12001/llama-server")
        info.size, info.mode = len(data), 0o755
        bundle.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def fake_download(fail=False):
    def download(files, folder, progress, failure):
        folder.mkdir(parents=True)
        if fail:
            raise addons.AddonError(failure)
        assert [name for *_, name in files] == ["runtime.tar.gz", "model.gguf"]
        (folder / "runtime.tar.gz").write_bytes(runtime_tarball())
        (folder / "model.gguf").write_bytes(b"GGUF model bytes")
        progress(sum(size for _, _, size, _ in files))
        return [folder / "runtime.tar.gz", folder / "model.gguf"]
    return download


def queued(user):
    return LocalModelDownload.objects.create(model=local_model_addon.ADDON, status=DownloadStatus.QUEUED, stage="queued", requested_by=user)


def test_install_downloads_unpacks_and_tests_the_model(local, demo_user):
    row = queued(demo_user)
    with patch.object(addons, "download", side_effect=fake_download()):
        local_model_addon.run_install(row.pk)
    row.refresh_from_db()
    assert row.status == DownloadStatus.SUCCEEDED, row.message
    install = local_model_addon.current_dir()
    assert (install / "model.gguf").is_file() and local_model_addon.llama_server(install / "runtime") is not None
    assert not (install / "downloads").exists()
    assert row.total_bytes == local_model_addon.MODEL[2] + local_model_addon.runtime_asset()[2]


@pytest.mark.parametrize("failure", ["download", "test"])
def test_a_failed_install_removes_everything_it_added(local, demo_user, failure):
    row = queued(demo_user)
    chat_error = llama_runtime.LlamaRuntimeError("The local model stopped while starting (often too little memory for Docker).")
    with patch.object(addons, "download", side_effect=fake_download(fail=failure == "download")), \
            patch.object(llama_runtime, "chat", side_effect=chat_error if failure == "test" else None, return_value='{"ok": true}'):
        local_model_addon.run_install(row.pk)
    row.refresh_from_db()
    assert row.status == DownloadStatus.FAILED and "Everything it downloaded was removed; you can install again." in row.message
    assert local_model_addon.current_dir() is None
    assert not any(child.is_dir() for child in local.iterdir())


def test_progress_runs_through_download_unpack_and_test():
    spec = local_model_addon.ADDON_SPEC
    assert [spec.stage_percent(*args) for args in [("download", 0, 100), ("download", 50, 100), ("unpack", 100, 100), ("test", 100, 100)]] == [0, 46, 92, 95]


def test_the_processor_picks_the_runtime(monkeypatch):
    monkeypatch.setattr(local_model_addon.platform, "machine", lambda: "arm64")
    assert local_model_addon.runtime_asset()[0].endswith("ubuntu-arm64.tar.gz")
    monkeypatch.setattr(local_model_addon.platform, "machine", lambda: "riscv64")
    with pytest.raises(addons.AddonError, match="does not support this processor"):
        local_model_addon.runtime_asset()


def test_a_runtime_archive_cannot_write_outside_its_folder(local):
    archive = local / "evil.tar.gz"
    local.mkdir(parents=True)
    with tarfile.open(archive, "w:gz") as bundle:
        info = tarfile.TarInfo("../escaped")
        info.size = 1
        bundle.addfile(info, io.BytesIO(b"x"))
    with pytest.raises(addons.AddonError, match="Unpacking"):
        local_model_addon.unpack_runtime(archive, local / "runtime")
    assert not (local / "escaped").exists()


def test_the_runtime_starts_answers_and_stops(local):
    install = local / "install-1"
    binary = install / "runtime" / "llama-b12001" / "llama-server"
    binary.parent.mkdir(parents=True)
    binary.write_text(FAKE_SERVER, encoding="utf-8")
    binary.chmod(binary.stat().st_mode | stat.S_IEXEC)
    (install / "model.gguf").write_bytes(b"GGUF")
    with llama_runtime.server(install) as url:
        process_url = url
    assert llama_runtime.chat(install, "Say ok", max_tokens=10) == '{"ok": true}'
    import requests
    with pytest.raises(requests.RequestException):
        requests.get(f"{process_url}/health", timeout=1)  # stopped once the block ended


def test_a_missing_install_is_a_clear_error(local):
    with pytest.raises(llama_runtime.LlamaRuntimeError, match="not installed"):
        llama_runtime.chat(local / "nothing", "hi", max_tokens=5)


def test_the_api_installs_shows_progress_and_removes(local, api_client, demo_user):
    body = api_client.get("/api/v1/ai/local-model/").json()
    assert (body["status"], body["install"], body["model"]) == ("not_installed", None, "Qwen3.5-4B (Q4_K_M)")
    refused = api_client.put("/api/v1/ai/settings/", {"provider": "qwen35"}, format="json")
    assert refused.status_code == 400 and "Install it under Local first" in refused.json()["detail"]
    with patch("apps.ai.tasks.install_local_model.delay") as delay, \
            patch("django.db.transaction.on_commit", side_effect=lambda callback: callback()):
        started = api_client.post("/api/v1/ai/local-model/install/")
    assert started.status_code == 202 and delay.called and started.json()["install"]["status"] == DownloadStatus.QUEUED

    row = LocalModelDownload.objects.get(model=local_model_addon.ADDON)
    LocalModelDownload.objects.filter(pk=row.pk).update(status=DownloadStatus.RUNNING, stage="download", completed_bytes=500, total_bytes=1000)
    assert api_client.get("/api/v1/ai/local-model/").json()["install"]["percent"] == 46
    assert api_client.delete("/api/v1/ai/local-model/").status_code == 400  # still installing

    LocalModelDownload.objects.filter(pk=row.pk).update(status=DownloadStatus.QUEUED)
    with patch.object(addons, "download", side_effect=fake_download()):
        local_model_addon.run_install(row.pk)
    assert api_client.get("/api/v1/ai/local-model/").json()["status"] == "ready"
    assert api_client.put("/api/v1/ai/settings/", {"provider": "qwen35"}, format="json").status_code == 200

    # Removing it while in use switches text back to an API engine.
    removed = api_client.delete("/api/v1/ai/local-model/").json()
    assert (removed["status"], removed["install"]) == ("not_installed", None)
    assert not any(local.iterdir())
    assert UserAISettings.objects.get(user=demo_user).provider in {"deepseek", "openai", "anthropic"}
    assert api_client.get("/api/v1/ai/settings/").json()["provider"] != "qwen35"


def test_removing_the_model_in_use_returns_to_an_api_with_a_key(local, settings, demo_user):
    from cryptography.fernet import Fernet

    from apps.ai.engine import seal_key
    from apps.ai.services import fallback_api_provider

    settings.SOURCE_TOKEN_ENCRYPTION_KEYS = [Fernet.generate_key().decode()]
    settings.DEEPSEEK_API_KEY = settings.OPENAI_API_KEY = settings.ANTHROPIC_API_KEY = ""
    settings.AI_TEXT_PROVIDER = "openai"
    row = UserAISettings.objects.create(user=demo_user, provider="qwen35")
    assert fallback_api_provider(row) == "openai"  # no key anywhere: the server default
    row.sealed_keys = {"anthropic": seal_key(row, "anthropic", "sk-test-only-claude-key-1")}
    assert fallback_api_provider(row) == "anthropic"  # the engine the user already has a key for


def test_the_cloud_has_no_local_model(local, api_client, settings):
    settings.AI_LOCAL_MODEL_ENABLED = False
    assert api_client.get("/api/v1/ai/local-model/").json()["status"] == "unavailable"
    refused = api_client.post("/api/v1/ai/local-model/install/")
    assert refused.status_code == 400 and "your own computer" in refused.json()["detail"]
    assert api_client.get("/api/v1/ai/settings/").json()["local_model_status"] == "unavailable"


def test_resumed_downloads_continue_from_the_bytes_on_disk(tmp_path, monkeypatch):
    import hashlib
    from unittest.mock import MagicMock

    monkeypatch.setattr("apps.ai.addons.time.sleep", lambda seconds: None)
    whole = b"0123456789" * 1000
    calls = []

    def get(url, stream, timeout, headers):
        calls.append(headers.get("Range"))
        response = MagicMock()
        response.__enter__.return_value = response
        if len(calls) == 1:  # The first connection drops after half the file.
            response.status_code = 200
            def broken():
                yield whole[:5000]
                raise addons.requests.ConnectionError("dropped")
            response.iter_content.return_value = broken()
        else:
            response.status_code = 206
            response.iter_content.return_value = [whole[5000:]]
        return response

    with patch.object(addons.requests, "get", side_effect=get):
        paths = addons.download([("https://files.example/model.gguf", hashlib.sha256(whole).hexdigest(), len(whole), "model.gguf")],
                                tmp_path, lambda done: None, "Downloading the model failed.")
    assert calls == [None, "bytes=5000-"] and paths[0].read_bytes() == whole


def test_payload_is_json_ready(local, demo_user):
    queued(demo_user)
    from apps.ai.services import local_model_payload
    json.dumps(local_model_payload(), default=str)
