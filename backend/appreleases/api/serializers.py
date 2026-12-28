"""安卓安装包发布接口的请求和响应文档模型。"""

from __future__ import annotations

from rest_framework import serializers


class AppReleaseUploadRequestSerializer(serializers.Serializer):
    """管理员上传 APK 发布包请求。"""

    version_name = serializers.CharField(max_length=64, help_text="安卓版本展示名，例如 1.2.0")
    version_code = serializers.IntegerField(min_value=1, help_text="安卓整数版本号，必须唯一且递增")
    release_notes = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=2000,
        help_text="版本更新说明",
    )
    is_active = serializers.BooleanField(
        required=False,
        default=True,
        help_text="是否允许通过最新版本下载链接获取",
    )
    file = serializers.FileField(help_text="安卓 APK 安装包文件")


class AppReleaseUpdateRequestSerializer(serializers.Serializer):
    """管理员修改安装包发布说明或启用状态请求。"""

    release_notes = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=2000,
        help_text="版本更新说明",
    )
    is_active = serializers.BooleanField(
        required=False,
        help_text="是否允许通过最新版本下载链接获取",
    )
    expected_version = serializers.IntegerField(min_value=1, help_text="发布记录当前版本号")


class AppReleaseResponseSerializer(serializers.Serializer):
    """安卓安装包发布和下载信息。"""

    release_no = serializers.UUIDField(help_text="安装包发布 UUID")
    version_name = serializers.CharField(help_text="安卓版本展示名")
    version_code = serializers.IntegerField(help_text="安卓整数版本号")
    release_notes = serializers.CharField(help_text="版本更新说明")
    is_active = serializers.BooleanField(help_text="是否作为启用版本提供下载")
    download_url = serializers.CharField(help_text="可直接下载 APK 的稳定地址")
    file_name = serializers.CharField(help_text="原始 APK 文件名")
    content_type = serializers.CharField(help_text="下载响应 MIME 类型")
    byte_size = serializers.IntegerField(help_text="APK 文件大小，单位为字节")
    sha256 = serializers.CharField(help_text="APK 文件 SHA-256 摘要")
    version = serializers.IntegerField(help_text="发布记录乐观锁版本号")
    created_at = serializers.DateTimeField(help_text="发布时间")
    updated_at = serializers.DateTimeField(help_text="最近更新时间")


class AppReleaseListResponseSerializer(serializers.Serializer):
    """管理端安装包发布分页响应。"""

    items = AppReleaseResponseSerializer(many=True, help_text="安装包发布列表")
    total = serializers.IntegerField(help_text="发布记录总数")
    page = serializers.IntegerField(help_text="当前页码")
    page_size = serializers.IntegerField(help_text="每页数量")
