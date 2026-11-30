from __future__ import annotations

from rest_framework import serializers

from backend.media.models import MediaAsset


class MediaUploadRequestSerializer(serializers.Serializer):
    """用户资料、服务、动态等图片或动态视频上传请求。"""

    purpose = serializers.ChoiceField(
        choices=MediaAsset.Purpose.choices,
        help_text="媒体用途，包括用户资料、服务者资料、服务、动态、资讯和公司营业执照媒体",
    )
    file = serializers.FileField(help_text="图片支持 JPEG、PNG、WebP；动态视频支持 MP4")


class MediaAssetSummarySerializer(serializers.Serializer):
    """媒体安全摘要，不包含存储路径。"""

    media_id = serializers.UUIDField(help_text="媒体唯一标识")
    purpose = serializers.CharField(help_text="媒体用途")
    purpose_text = serializers.CharField(help_text="媒体用途中文含义")
    status = serializers.CharField(help_text="媒体状态")
    status_text = serializers.CharField(help_text="媒体状态中文含义")
    content_type = serializers.CharField(help_text="服务端校验后的 MIME 类型")
    media_type = serializers.CharField(help_text="媒体类型：IMAGE 或 VIDEO")
    byte_size = serializers.IntegerField(help_text="规范化文件大小，单位为字节")
    width = serializers.IntegerField(help_text="媒体宽度，单位为像素")
    height = serializers.IntegerField(help_text="媒体高度，单位为像素")
    duration_seconds = serializers.FloatField(help_text="视频时长，单位为秒；图片为 0")
    video_codec = serializers.CharField(help_text="视频编码；图片为空")
    audio_codec = serializers.CharField(help_text="音频编码；无音轨或图片为空")
    is_faststart = serializers.BooleanField(help_text="视频是否已将 moov 元数据前置")
    poster_url = serializers.CharField(
        allow_null=True,
        help_text="视频首帧封面的短期签名地址；图片为空",
    )
    content_url = serializers.CharField(help_text="受认证保护的媒体内容地址")
    display_url = serializers.CharField(
        help_text="可直接加载的短期签名媒体地址，不需要 Authorization"
    )
    display_url_expires_at = serializers.DateTimeField(
        help_text="display_url 过期时间，过期后重新请求业务接口获取新地址"
    )
    created_at = serializers.DateTimeField(help_text="媒体创建时间，RFC 3339 UTC 时间")


class MediaAssetResponseSerializer(MediaAssetSummarySerializer):
    """媒体上传结果。"""

    reused = serializers.BooleanField(help_text="是否为幂等重放或内容去重结果")
