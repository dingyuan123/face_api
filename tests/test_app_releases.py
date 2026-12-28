from __future__ import annotations

import io
import zipfile
from urllib.parse import urlparse

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from rest_framework.test import APIClient

from backend.appreleases.models import AppRelease
from tests.test_admin_v1 import create_admin, login_headers

pytestmark = pytest.mark.django_db


def apk_bytes(*, manifest: bool = True) -> bytes:
    """生成结构最小但可识别的 APK 测试文件。"""

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        if manifest:
            archive.writestr("AndroidManifest.xml", "<manifest />")
        archive.writestr("classes.dex", "dex")
    return buffer.getvalue()


def upload_apk(
    client: APIClient,
    headers: dict[str, str],
    *,
    version_code: int = 100,
    version_name: str = "1.0.0",
    name: str = "jianmianliao.apk",
):
    return client.post(
        reverse("admin-v1-app-releases"),
        {
            "version_name": version_name,
            "version_code": version_code,
            "release_notes": "首个测试版本",
            "file": SimpleUploadedFile(name, apk_bytes()),
        },
        format="multipart",
        **headers,
    )


def test_admin_upload_apk_and_public_download_link_works(tmp_path, settings) -> None:
    settings.MEDIA_ROOT = str(tmp_path)
    client = APIClient()
    create_admin("13800137001")
    headers = login_headers(client, "13800137001")

    uploaded = upload_apk(client, headers)
    data = uploaded.json()["data"]

    assert uploaded.status_code == 201
    assert data["version_name"] == "1.0.0"
    assert data["version_code"] == 100
    assert data["download_url"].endswith(f"/app-releases/{data['release_no']}/download/")
    assert data["byte_size"] > 0
    assert len(data["sha256"]) == 64

    latest = client.get(reverse("v1:app-release-latest"))
    assert latest.status_code == 200
    assert latest.json()["data"]["release_no"] == data["release_no"]

    download = client.get(urlparse(data["download_url"]).path)
    assert download.status_code == 200
    assert download["Content-Type"] == "application/vnd.android.package-archive"
    assert "attachment;" in download["Content-Disposition"]
    assert b"".join(download.streaming_content) == apk_bytes()
    assert AppRelease.objects.count() == 1


def test_app_release_upload_is_idempotent_and_rejects_invalid_apk(tmp_path, settings) -> None:
    settings.MEDIA_ROOT = str(tmp_path)
    client = APIClient()
    create_admin("13800137002")
    headers = login_headers(client, "13800137002")
    payload = {
        "version_name": "1.0.1",
        "version_code": 101,
        "release_notes": "幂等测试",
        "file": SimpleUploadedFile("jianmianliao.apk", apk_bytes()),
    }

    first = client.post(
        reverse("admin-v1-app-releases"),
        payload,
        format="multipart",
        HTTP_IDEMPOTENCY_KEY="apk-release-1",
        **headers,
    )
    replay = client.post(
        reverse("admin-v1-app-releases"),
        {
            "version_name": "1.0.1",
            "version_code": 101,
            "release_notes": "幂等测试",
            "file": SimpleUploadedFile("jianmianliao.apk", apk_bytes()),
        },
        format="multipart",
        HTTP_IDEMPOTENCY_KEY="apk-release-1",
        **headers,
    )

    assert first.status_code == 201
    assert replay.status_code == 200
    assert replay.json()["data"]["release_no"] == first.json()["data"]["release_no"]
    assert AppRelease.objects.count() == 1

    invalid = client.post(
        reverse("admin-v1-app-releases"),
        {
            "version_name": "1.0.2",
            "version_code": 102,
            "file": SimpleUploadedFile("invalid.apk", b"not-an-apk"),
        },
        format="multipart",
        **headers,
    )
    assert invalid.status_code == 400
    assert invalid.json()["code"] == "APP_RELEASE_UPLOAD_INVALID"
    assert AppRelease.objects.count() == 1


def test_disabled_release_is_hidden_from_latest_but_history_download_remains(
    tmp_path, settings
) -> None:
    settings.MEDIA_ROOT = str(tmp_path)
    client = APIClient()
    create_admin("13800137003")
    headers = login_headers(client, "13800137003")
    created = upload_apk(client, headers, version_code=103, version_name="1.0.3")
    release = created.json()["data"]

    disabled = client.patch(
        reverse("admin-v1-app-release-detail", args=[release["release_no"]]),
        {"is_active": False, "expected_version": release["version"]},
        format="json",
        **headers,
    )
    assert disabled.status_code == 200

    latest = client.get(reverse("v1:app-release-latest"))
    assert latest.status_code == 404
    history = client.get(reverse("v1:app-release-detail", args=[release["release_no"]]))
    assert history.status_code == 200
    assert history.json()["data"]["is_active"] is False
    download = client.get(reverse("v1:app-release-download", args=[release["release_no"]]))
    assert download.status_code == 200
