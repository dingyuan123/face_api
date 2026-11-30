from __future__ import annotations

import io
from typing import ClassVar

from django.conf import settings
from django.http import FileResponse, HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.authentication import BaseAuthentication
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import AllowAny, BasePermission, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from backend.accounts.authentication import BearerTokenAuthentication
from backend.common.errors import ERROR_MESSAGES, ErrorCode
from backend.common.exceptions import ApiError
from backend.media.api.serializers import (
    MediaAssetResponseSerializer,
    MediaUploadRequestSerializer,
)
from backend.media.models import MediaAsset
from backend.media.services import (
    get_accessible_media,
    media_payload,
    open_media,
    upload_image,
    upload_video,
    validate_media_display_token,
)


def _byte_range_from_header(value: str, file_size: int) -> tuple[int, int] | None:
    """解析单段 HTTP Range，不支持 multipart/byteranges。"""
    if not value.startswith("bytes=") or "," in value:
        return None
    raw_range = value.removeprefix("bytes=").strip()
    if "-" not in raw_range:
        return None
    raw_start, raw_end = raw_range.split("-", 1)
    try:
        if not raw_start:
            suffix_length = int(raw_end)
            if suffix_length <= 0:
                return None
            return max(0, file_size - suffix_length), file_size - 1
        start = int(raw_start)
        end = int(raw_end) if raw_end else file_size - 1
    except ValueError:
        return None
    if start < 0 or end < start or start >= file_size:
        return None
    return start, min(end, file_size - 1)


def _media_file_response(
    *,
    asset: MediaAsset,
    request: Request,
    cache_control: str,
) -> FileResponse | HttpResponse:
    """返回普通或 Range 媒体响应，支持 iOS 播放器分段加载。"""
    common_headers = {
        "Cache-Control": cache_control,
        "X-Content-Type-Options": "nosniff",
        "Accept-Ranges": "bytes",
    }
    range_header = request.headers.get("Range")
    if not range_header:
        response = FileResponse(
            open_media(asset),
            content_type=asset.content_type,
            filename=f"{asset.public_id}.{asset.extension}",
            as_attachment=False,
        )
        for header_name, header_value in common_headers.items():
            response[header_name] = header_value
        return response
    byte_range = _byte_range_from_header(range_header, asset.byte_size)
    if byte_range is None:
        response = HttpResponse(status=416)
        for header_name, header_value in common_headers.items():
            response[header_name] = header_value
        response["Content-Range"] = f"bytes */{asset.byte_size}"
        return response
    start, end = byte_range
    source = open_media(asset)
    source.seek(start)
    content = io.BytesIO(source.read(end - start + 1))
    response = FileResponse(
        content,
        status=206,
        content_type=asset.content_type,
        filename=f"{asset.public_id}.{asset.extension}",
        as_attachment=False,
    )
    for header_name, header_value in common_headers.items():
        response[header_name] = header_value
    response["Content-Range"] = f"bytes {start}-{end}/{asset.byte_size}"
    return response


class MediaUploadView(APIView):
    authentication_classes: ClassVar[list[type[BaseAuthentication]]] = [BearerTokenAuthentication]
    permission_classes: ClassVar[list[type[BasePermission]]] = [IsAuthenticated]
    parser_classes: ClassVar[list[type]] = [MultiPartParser, FormParser]

    @extend_schema(
        summary="上传图片或动态视频",
        description=(
            "图片会移除 EXIF，动态视频校验 MP4 结构和时长；后续可通过存储适配器切换到 OSS/COS。"
        ),
        request=MediaUploadRequestSerializer,
        responses={200: MediaAssetResponseSerializer, 201: MediaAssetResponseSerializer},
        parameters=[
            OpenApiParameter(
                "Idempotency-Key",
                location=OpenApiParameter.HEADER,
                type=str,
                required=False,
                description="重复上传同一文件时使用的幂等键。",
            )
        ],
    )
    def post(self, request: Request) -> Response:
        serializer = MediaUploadRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        uploaded = serializer.validated_data["file"]
        purpose = serializer.validated_data["purpose"]
        max_upload_bytes = (
            settings.MOMENT_VIDEO_MAX_UPLOAD_BYTES
            if purpose == MediaAsset.Purpose.MOMENT_VIDEO
            else settings.MEDIA_MAX_UPLOAD_BYTES
        )
        if uploaded.size > max_upload_bytes:
            raise ApiError(
                ErrorCode.MEDIA_UPLOAD_TOO_LARGE,
                ERROR_MESSAGES[ErrorCode.MEDIA_UPLOAD_TOO_LARGE],
                status_code=413,
            )
        upload_data = uploaded.read()
        if purpose == MediaAsset.Purpose.MOMENT_VIDEO:
            result = upload_video(
                user=request.user,
                purpose=purpose,
                data=upload_data,
                idempotency_key=request.headers.get("Idempotency-Key"),
            )
        else:
            result = upload_image(
                user=request.user,
                purpose=purpose,
                data=upload_data,
                idempotency_key=request.headers.get("Idempotency-Key"),
            )
        payload = {**media_payload(result.asset, request), "reused": result.reused}
        return Response(payload, status=200 if result.reused else 201)


class MediaContentView(APIView):
    authentication_classes: ClassVar[list[type[BaseAuthentication]]] = [BearerTokenAuthentication]
    permission_classes: ClassVar[list[type[BasePermission]]] = [IsAuthenticated]

    @extend_schema(
        summary="读取本人或管理端可访问的媒体文件",
        auth=[{"BearerTokenAuth": []}],
        responses={200: OpenApiTypes.BINARY},
    )
    def get(self, request: Request, media_id: str) -> FileResponse | HttpResponse:
        asset = get_accessible_media(viewer=request.user, media_id=media_id)
        return _media_file_response(
            asset=asset,
            request=request,
            cache_control="private, no-store",
        )


class MediaDisplayView(APIView):
    """无 Authorization 的短期签名图片展示接口。"""

    authentication_classes: ClassVar[list[type[BaseAuthentication]]] = []
    permission_classes: ClassVar[list[type[BasePermission]]] = [AllowAny]

    @extend_schema(
        auth=[],
        summary="加载短期签名媒体图片",
        description="签名有效期内可重复加载；签名错误返回 403，过期返回 410。",
        responses={200: OpenApiTypes.BINARY},
        parameters=[
            OpenApiParameter(
                "expires",
                location=OpenApiParameter.QUERY,
                type=int,
                required=True,
                description="签名过期时间，Unix 秒",
            ),
            OpenApiParameter(
                "key_version",
                location=OpenApiParameter.QUERY,
                type=str,
                required=True,
                description="签名密钥版本",
            ),
            OpenApiParameter(
                "signature",
                location=OpenApiParameter.QUERY,
                type=str,
                required=True,
                description="服务端生成的短期访问签名",
            ),
        ],
    )
    def get(self, request: Request, media_id: str) -> FileResponse | HttpResponse:
        asset = validate_media_display_token(
            media_id=media_id,
            expires_at=request.query_params.get("expires", ""),
            key_version=request.query_params.get("key_version", ""),
            signature=request.query_params.get("signature", ""),
        )
        return _media_file_response(
            asset=asset,
            request=request,
            cache_control="private, max-age=300",
        )
