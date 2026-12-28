"""安卓安装包发布、校验、查询和下载服务。"""

from __future__ import annotations

import hashlib
import re
import uuid
import zipfile
from pathlib import Path
from typing import Any

from django.conf import settings
from django.core.files.uploadedfile import UploadedFile
from django.db import IntegrityError, transaction
from django.urls import reverse

from backend.adminops.auth import write_admin_operation
from backend.appreleases.models import AppRelease
from backend.appreleases.storage import (
    build_storage_key,
    delete_release,
    open_release,
    save_upload,
)
from backend.common.crypto import sensitive_fingerprint
from backend.common.errors import ERROR_MESSAGES, ErrorCode
from backend.common.exceptions import ApiError

APK_CONTENT_TYPE = "application/vnd.android.package-archive"


def _invalid(message: str, *, field: str = "file") -> ApiError:
    """构造安装包发布参数错误。"""

    return ApiError(
        ErrorCode.APP_RELEASE_UPLOAD_INVALID,
        message,
        status_code=400,
        details={field: message},
    )


def _safe_file_name(value: str) -> str:
    """保留文件名展示信息，但移除目录分隔符和危险字符。"""

    name = Path(str(value or "")).name.strip()
    name = re.sub(r"[^A-Za-z0-9._-]", "_", name)
    return name[:255] or "app-release.apk"


def _validate_and_hash_upload(uploaded: UploadedFile) -> tuple[str, int]:
    """流式校验 APK 结构并计算文件摘要，避免把大安装包完整读入内存。"""

    if not uploaded or not uploaded.size:
        raise _invalid("APK 文件不能为空")
    if uploaded.size > settings.APP_RELEASE_MAX_UPLOAD_BYTES:
        raise ApiError(
            ErrorCode.APP_RELEASE_UPLOAD_TOO_LARGE,
            ERROR_MESSAGES[ErrorCode.APP_RELEASE_UPLOAD_TOO_LARGE],
            status_code=413,
        )
    if not str(uploaded.name or "").lower().endswith(".apk"):
        raise _invalid("安装包文件必须使用 .apk 扩展名", field="file")

    try:
        uploaded.seek(0)
        with zipfile.ZipFile(uploaded) as archive:
            names = set(archive.namelist())
            if "AndroidManifest.xml" not in names:
                raise _invalid("APK 文件缺少 AndroidManifest.xml", field="file")
    except zipfile.BadZipFile as exc:
        raise _invalid("APK 文件不是有效的 ZIP 安装包", field="file") from exc
    finally:
        uploaded.seek(0)

    digest = hashlib.sha256()
    size = 0
    for chunk in uploaded.chunks():
        digest.update(chunk)
        size += len(chunk)
    uploaded.seek(0)
    return digest.hexdigest(), size


def app_release_payload(
    release: AppRelease,
    *,
    request: Any = None,
    include_file: bool = True,
) -> dict[str, Any]:
    """返回安装包版本和稳定下载地址，不暴露存储路径。"""

    download_path = reverse("v1:app-release-download", args=[str(release.release_no)])
    download_url = request.build_absolute_uri(download_path) if request else download_path
    payload: dict[str, Any] = {
        "release_no": str(release.release_no),
        "version_name": release.version_name,
        "version_code": release.version_code,
        "release_notes": release.release_notes,
        "is_active": release.is_active,
        "download_url": download_url,
        "version": release.version,
        "created_at": release.created_at,
        "updated_at": release.updated_at,
    }
    if include_file:
        payload.update(
            {
                "file_name": release.file_name,
                "content_type": release.content_type,
                "byte_size": release.byte_size,
                "sha256": release.sha256,
            }
        )
    return payload


def get_latest_release(*, request: Any = None) -> dict[str, Any]:
    """返回当前启用且版本号最高的安卓安装包。"""

    release = AppRelease.objects.filter(is_active=True).order_by("-version_code", "-id").first()
    if release is None:
        raise ApiError(
            ErrorCode.APP_RELEASE_NOT_FOUND,
            ERROR_MESSAGES[ErrorCode.APP_RELEASE_NOT_FOUND],
            status_code=404,
        )
    return app_release_payload(release, request=request)


def get_release(*, release_no: str, request: Any = None) -> dict[str, Any]:
    """按发布 UUID 查询任意历史安装包版本。"""

    release = AppRelease.objects.filter(release_no=release_no).first()
    if release is None:
        raise ApiError(
            ErrorCode.APP_RELEASE_NOT_FOUND,
            ERROR_MESSAGES[ErrorCode.APP_RELEASE_NOT_FOUND],
            status_code=404,
        )
    return app_release_payload(release, request=request)


def get_release_for_download(*, release_no: str | None = None) -> AppRelease:
    """返回可下载的指定版本；未指定版本时返回最新启用版本。"""

    queryset = AppRelease.objects.all()
    if release_no:
        release = queryset.filter(release_no=release_no).first()
    else:
        release = queryset.filter(is_active=True).order_by("-version_code", "-id").first()
    if release is None:
        raise ApiError(
            ErrorCode.APP_RELEASE_NOT_FOUND,
            ERROR_MESSAGES[ErrorCode.APP_RELEASE_NOT_FOUND],
            status_code=404,
        )
    return release


def open_app_release(release: AppRelease):
    """打开已保存的 APK 文件供下载响应流式读取。"""

    return open_release(release.storage_key)


def list_app_releases(*, request: Any = None, page: int = 1, page_size: int = 20) -> dict[str, Any]:
    """分页返回管理端安装包发布记录。"""

    queryset = AppRelease.objects.all()
    total = queryset.count()
    items = queryset.order_by("-version_code", "-id")[(page - 1) * page_size : page * page_size]
    return {
        "items": [app_release_payload(item, request=request) for item in items],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


def create_app_release(
    *,
    operator,
    uploaded: UploadedFile,
    payload: dict[str, Any],
    idempotency_key: str | None = None,
    request: Any = None,
) -> tuple[dict[str, Any], bool]:
    """校验并保存 APK 发布记录，支持上传幂等和管理员审计。"""

    key = (idempotency_key or "").strip()
    if key and len(key) > 128:
        raise ApiError(
            ErrorCode.ADMIN_IDEMPOTENCY_CONFLICT,
            "Idempotency-Key 长度必须在 1 到 128 之间",
            status_code=400,
        )
    version_name = str(payload["version_name"]).strip()
    version_code = int(payload["version_code"])
    release_notes = str(payload.get("release_notes", "")).strip()
    is_active = bool(payload.get("is_active", True))
    if not version_name:
        raise _invalid("版本名称不能为空", field="version_name")
    if version_code <= 0:
        raise _invalid("版本号必须大于 0", field="version_code")
    sha256, byte_size = _validate_and_hash_upload(uploaded)
    fingerprint = sensitive_fingerprint(
        {
            "version_name": version_name,
            "version_code": version_code,
            "release_notes": release_notes,
            "is_active": is_active,
            "sha256": sha256,
            "byte_size": byte_size,
        }
    )
    if key:
        existing = AppRelease.objects.filter(idempotency_key=key).first()
        if existing:
            if existing.request_fingerprint != fingerprint:
                raise ApiError(
                    ErrorCode.ADMIN_IDEMPOTENCY_CONFLICT,
                    ERROR_MESSAGES[ErrorCode.ADMIN_IDEMPOTENCY_CONFLICT],
                    status_code=409,
                )
            return app_release_payload(existing, request=request), True

    if AppRelease.objects.filter(version_code=version_code).exists():
        raise _invalid("该版本号已经发布", field="version_code")

    release_no = str(uuid.uuid4())
    storage_key = build_storage_key(release_no=release_no)
    stored_key = save_upload(storage_key, uploaded)
    try:
        with transaction.atomic():
            release = AppRelease.objects.create(
                version_name=version_name,
                version_code=version_code,
                file_name=_safe_file_name(uploaded.name),
                storage_key=stored_key,
                content_type=APK_CONTENT_TYPE,
                byte_size=byte_size,
                sha256=sha256,
                release_notes=release_notes,
                is_active=is_active,
                uploaded_by=operator,
                idempotency_key=key or None,
                request_fingerprint=fingerprint,
            )
    except IntegrityError as exc:
        delete_release(stored_key)
        raise _invalid("该版本号已经发布", field="version_code") from exc
    write_admin_operation(
        operator=operator,
        action="APP_RELEASE_CREATE",
        target_type="APP_RELEASE",
        target_id=str(release.release_no),
        after_state=app_release_payload(release),
        idempotency_key=key,
    )
    return app_release_payload(release, request=request), False


def update_app_release(
    *,
    operator,
    release_no: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """使用乐观锁更新安装包发布说明和启用状态。"""

    expected_version = int(payload["expected_version"])
    with transaction.atomic():
        release = AppRelease.objects.select_for_update().filter(release_no=release_no).first()
        if release is None:
            raise ApiError(
                ErrorCode.APP_RELEASE_NOT_FOUND,
                ERROR_MESSAGES[ErrorCode.APP_RELEASE_NOT_FOUND],
                status_code=404,
            )
        if release.version != expected_version:
            raise ApiError(
                ErrorCode.APP_RELEASE_VERSION_CONFLICT,
                ERROR_MESSAGES[ErrorCode.APP_RELEASE_VERSION_CONFLICT],
                status_code=409,
            )
        before = app_release_payload(release)
        if "release_notes" in payload:
            release.release_notes = str(payload["release_notes"]).strip()
        if "is_active" in payload:
            release.is_active = bool(payload["is_active"])
        release.version += 1
        release.save(update_fields=["release_notes", "is_active", "version", "updated_at"])
        result = app_release_payload(release)
        write_admin_operation(
            operator=operator,
            action="APP_RELEASE_UPDATE",
            target_type="APP_RELEASE",
            target_id=str(release.release_no),
            before_state=before,
            after_state=result,
        )
        return result
