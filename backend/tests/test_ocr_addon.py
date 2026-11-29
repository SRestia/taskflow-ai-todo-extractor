"""The optional local OCR add-on: install with progress, clean rollback on failure, and removal."""
import hashlib
import json
import sys
from unittest.mock import MagicMock, patch

import pytest

from apps.ai import ocr_addon
from apps.ai.models import DownloadStatus, LocalModelDownload

WHEEL = b"wheel-bytes"


@pytest.fixture
def addon(settings, tmp_path, monkeypatch):
    settings.OCR_ADDON_DIR = str(tmp_path / "ocr")
    settings.AI_VISION_PROVIDER = "hybrid_ocr"
    # Here "installed" means the add-on folder is switched on (the OCR packages themselves are not in CI).
    monkeypatch.setattr("apps.ai.engine.ocr_installed", ocr_addon.activate)
    for name in ("EASYOCR_MODULE_PATH", "PADDLE_PDX_CACHE_HOME", "PADDLEX_HOME"):
        monkeypatch.setenv(name, "unset-by-test")  # restored afterwards, whatever activate() sets
    monkeypatch.setattr(sys, "path", list(sys.path))
    return tmp_path / "ocr"


def queued_row(user):
    return LocalModelDownload.objects.create(model=ocr_addon.ADDON, status=DownloadStatus.QUEUED, stage="queued", requested_by=user)


def fake_steps(fail_on=None):
    """Stand-ins for the venv, pip and warm-up steps; fail_on names the step that raises."""
    def make_venv(install):
        (install / "venv").mkdir()
        (install / "venv" / "pyvenv.cfg").write_text("home = /usr/local/bin", encoding="utf-8")
        return install / "venv" / "bin" / "python"

    def run_step(python, args, failure, heartbeat=None, env=None):
        step = "install" if "pip" in args else "models" if "easyocr.Reader" in " ".join(args) else "test"
        if step == fail_on:
            raise ocr_addon.OcrInstallError(failure)

    def download(files, folder, progress):
        folder.mkdir(parents=True)
        if fail_on == "download":
            raise ocr_addon.OcrInstallError("Downloading the packages failed. Check the internet connection.")
        progress(sum(size for _, _, size in files))
        (folder / "torch.whl").write_bytes(WHEEL)
        return [folder / "torch.whl"]

    return [
        patch.object(ocr_addon, "make_venv", side_effect=make_venv),
        patch.object(ocr_addon, "resolve", return_value=[("https://files.example/torch.whl", "", 600), ("https://files.example/easyocr.whl", "", 400)]),
        patch.object(ocr_addon, "download", side_effect=download),
        patch.object(ocr_addon, "run_step", side_effect=run_step),
    ]


def run(download_id, fail_on=None):
    patches = fake_steps(fail_on)
    for item in patches:
        item.start()
    try:
        ocr_addon.run_install(download_id)
    finally:
        for item in patches:
            item.stop()


def test_a_successful_install_is_switched_on_and_replaces_leftovers(addon, demo_user):
    (addon / "install-old-failed").mkdir(parents=True)
    row = queued_row(demo_user)
    run(row.pk)
    row.refresh_from_db()
    assert (row.status, row.stage, row.completed_bytes, row.total_bytes) == (DownloadStatus.SUCCEEDED, "test", 1000, 1000)
    install = ocr_addon.current_dir()
    assert install is not None and (install / "READY").is_file() and not (install / "wheels").exists()
    assert not (addon / "install-old-failed").exists()
    assert [child.name for child in addon.iterdir() if child.is_dir()] == [install.name]


@pytest.mark.parametrize("step", ["download", "install", "models", "test"])
def test_a_failed_install_removes_everything_it_added_and_keeps_the_previous_one(addon, demo_user, step):
    run(queued_row(demo_user).pk)
    previous = ocr_addon.current_dir()
    row = queued_row(demo_user) if not LocalModelDownload.objects.exists() else LocalModelDownload.objects.get()
    row.status = DownloadStatus.QUEUED
    row.save()
    run(row.pk, fail_on=step)
    row.refresh_from_db()
    assert row.status == DownloadStatus.FAILED and "removed; you can install again" in row.message
    assert ocr_addon.current_dir() == previous
    assert [child.name for child in addon.iterdir() if child.is_dir()] == [previous.name]


def test_a_first_install_that_fails_leaves_nothing_behind(addon, demo_user):
    row = queued_row(demo_user)
    run(row.pk, fail_on="download")
    row.refresh_from_db()
    assert row.status == DownloadStatus.FAILED and "Check the internet connection" in row.message
    assert ocr_addon.current_dir() is None
    assert not any(child.is_dir() for child in addon.iterdir())


def test_progress_moves_by_stage_and_by_downloaded_bytes():
    assert ocr_addon.stage_percent("queued", 0, 0) == 0
    assert ocr_addon.stage_percent("download", 0, 1000) == 3
    assert ocr_addon.stage_percent("download", 500, 1000) == 39
    assert ocr_addon.stage_percent("download", 1000, 1000) == 75
    assert ocr_addon.stage_percent("models", 1000, 1000) == 85
    assert ocr_addon.stage_percent("test", 1000, 1000) == 97


def test_the_api_installs_reports_progress_and_removes(addon, api_client, demo_user):
    assert api_client.get("/api/v1/ai/local-ocr/").json() == {"status": "not_installed", "size_bytes": 0, "install": None}
    with patch("apps.ai.tasks.install_local_ocr.delay") as delay, \
            patch("django.db.transaction.on_commit", side_effect=lambda callback: callback()):
        started = api_client.post("/api/v1/ai/local-ocr/install/")
    assert started.status_code == 202 and delay.called
    assert started.json()["install"]["status"] == DownloadStatus.QUEUED

    row = LocalModelDownload.objects.get(model=ocr_addon.ADDON)
    LocalModelDownload.objects.filter(pk=row.pk).update(status=DownloadStatus.RUNNING, stage="download", completed_bytes=250, total_bytes=1000)
    install = api_client.get("/api/v1/ai/local-ocr/").json()["install"]
    assert (install["stage"], install["percent"], install["completed_bytes"]) == ("download", 21, 250)
    busy = api_client.delete("/api/v1/ai/local-ocr/")
    assert busy.status_code == 400 and "being installed" in busy.json()["detail"]

    LocalModelDownload.objects.filter(pk=row.pk).update(status=DownloadStatus.QUEUED)
    run(row.pk)
    body = api_client.get("/api/v1/ai/local-ocr/").json()
    assert body["install"]["percent"] == 100 and body["size_bytes"] > 0
    (addon / "last-install.log").write_text("pip output", encoding="utf-8")
    from apps.ai.models import UserAISettings
    UserAISettings.objects.create(user=demo_user, provider="deepseek", image_provider="ocr")
    removed = api_client.delete("/api/v1/ai/local-ocr/").json()
    assert UserAISettings.objects.get(user=demo_user).image_provider == ""  # back to the text engine
    assert removed == {"status": "not_installed", "size_bytes": 0, "install": None}
    assert not any(addon.iterdir()) and ocr_addon.current_dir() is None


def test_the_cloud_cannot_install_local_ocr(addon, api_client, settings):
    settings.AI_VISION_PROVIDER = "placeholder"
    refused = api_client.post("/api/v1/ai/local-ocr/install/")
    assert refused.status_code == 400 and "your own computer" in refused.json()["detail"]
    assert api_client.get("/api/v1/ai/local-ocr/").json()["status"] == "unavailable"


def test_an_install_that_stopped_responding_reads_as_failed(addon, api_client, demo_user):
    from datetime import timedelta
    from django.utils import timezone

    row = queued_row(demo_user)
    LocalModelDownload.objects.filter(pk=row.pk).update(status=DownloadStatus.RUNNING, stage="download",
                                                       updated_at=timezone.now() - timedelta(minutes=20))
    install = api_client.get("/api/v1/ai/local-ocr/").json()["install"]
    assert install["status"] == DownloadStatus.FAILED and "stopped responding" in install["message"]


def test_activate_makes_the_installed_packages_and_models_visible(addon, monkeypatch):
    install = addon / "install-1"
    packages = ocr_addon.site_packages(install)
    packages.mkdir(parents=True)
    (install / "READY").write_text(json.dumps({"size_bytes": 5}), encoding="utf-8")
    (addon / "current.json").write_text(json.dumps({"dir": "install-1"}), encoding="utf-8")
    assert ocr_addon.activate() is True
    assert sys.path[-1] == str(packages)  # appended: the app's own packages keep priority
    assert ocr_addon.installed_size() == 5
    import os
    assert os.environ["EASYOCR_MODULE_PATH"] == str(install / "models" / "easyocr")
    assert os.environ["PADDLE_PDX_CACHE_HOME"] == str(install / "models" / "paddlex")


def test_downloads_are_hash_checked_and_retried(addon, monkeypatch):
    monkeypatch.setattr("apps.ai.addons.time.sleep", lambda seconds: None)
    good = hashlib.sha256(WHEEL).hexdigest()

    def response(body):
        mock = MagicMock()
        mock.__enter__.return_value = mock
        mock.iter_content.return_value = [body]
        return mock

    with patch.object(ocr_addon.requests, "get", side_effect=[response(b"corrupt"), response(WHEEL)]) as get:
        seen = []
        paths = ocr_addon.download([("https://files.example/pkg/torch-2.14.1%2Bcpu-cp313.whl", good, len(WHEEL))], addon / "wheels", seen.append)
    assert get.call_count == 2 and paths[0].name == "torch-2.14.1+cpu-cp313.whl" and paths[0].read_bytes() == WHEEL
    assert seen[-1] == len(WHEEL)

    with patch.object(ocr_addon.requests, "get", side_effect=[response(b"corrupt")] * 3):
        with pytest.raises(ocr_addon.OcrInstallError, match="Downloading the packages failed"):
            ocr_addon.download([("https://files.example/torch.whl", good, len(WHEEL))], addon / "wheels", seen.append)
