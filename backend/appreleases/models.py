"""安卓安装包发布记录模型。"""

from __future__ import annotations

import uuid
from typing import ClassVar

from django.conf import settings
from django.db import models


class AppRelease(models.Model):
    """安卓 APK 发布版本和下载文件元数据表。"""

    id = models.BigAutoField(primary_key=True, db_comment="安装包发布记录自增主键")
    release_no = models.UUIDField(
        default=uuid.uuid4,
        unique=True,
        editable=False,
        db_comment="对外安装包发布 UUID，用于稳定下载链接",
    )
    version_name = models.CharField(max_length=64, db_comment="安卓版本展示名，例如 1.2.0")
    version_code = models.PositiveIntegerField(
        unique=True,
        db_comment="安卓版本整数版本号，必须随发布递增",
    )
    file_name = models.CharField(max_length=255, db_comment="上传时的原始 APK 文件名")
    storage_key = models.CharField(max_length=255, unique=True, db_comment="安装包存储对象键")
    content_type = models.CharField(
        max_length=128,
        default="application/vnd.android.package-archive",
        db_comment="下载响应使用的安卓安装包 MIME 类型",
    )
    byte_size = models.PositiveBigIntegerField(db_comment="APK 文件大小，单位为字节")
    sha256 = models.CharField(max_length=64, db_comment="APK 文件 SHA-256 完整性摘要")
    release_notes = models.TextField(blank=True, default="", db_comment="版本更新说明")
    is_active = models.BooleanField(default=True, db_comment="是否允许通过最新版本链接下载")
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="app_releases",
        db_comment="上传安装包的管理员用户",
    )
    idempotency_key = models.CharField(
        max_length=128,
        null=True,
        blank=True,
        unique=True,
        db_comment="上传请求幂等键，同键同请求返回同一发布记录",
    )
    request_fingerprint = models.CharField(
        max_length=64,
        db_comment="上传版本和文件摘要一致性指纹，用于识别同幂等键不同请求",
    )
    version = models.PositiveIntegerField(default=1, db_comment="发布记录乐观锁版本号")
    created_at = models.DateTimeField(auto_now_add=True, db_comment="安装包发布创建时间")
    updated_at = models.DateTimeField(auto_now=True, db_comment="安装包发布最近更新时间")

    class Meta:
        db_table = "app_releases"
        db_table_comment = "安卓 APK 发布版本、文件摘要和下载状态表"
        ordering: ClassVar[list[str]] = ["-version_code", "-id"]

    def __str__(self) -> str:
        return f"AppRelease({self.version_name})"
