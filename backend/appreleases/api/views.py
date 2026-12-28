"""安卓安装包公开下载和管理端发布接口。"""

from __future__ import annotations

from typing import ClassVar

from django.http import FileResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.authentication import BaseAuthentication
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import AllowAny, BasePermission, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from backend.adminops.auth import AdminBearerTokenAuthentication, require_admin_permission
from backend.appreleases.api.serializers import (
    AppReleaseListResponseSerializer,
    AppReleaseResponseSerializer,
    AppReleaseUpdateRequestSerializer,
    AppReleaseUploadRequestSerializer,
)
from backend.appreleases.services import (
    create_app_release,
    get_latest_release,
    get_release,
    get_release_for_download,
    list_app_releases,
    open_app_release,
    update_app_release,
)


def _integer_query(request: Request, name: str, default: int, minimum: int, maximum: int) -> int:
    """读取并限制分页查询参数。"""

    raw = request.query_params.get(name)
    if raw in {None, ""}:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return max(minimum, min(value, maximum))


class AppReleaseLatestView(APIView):
    """无需登录查询最新安卓安装包。"""

    authentication_classes: ClassVar[list[type[BaseAuthentication]]] = []
    permission_classes: ClassVar[list[type[BasePermission]]] = [AllowAny]

    @extend_schema(
        auth=[],
        operation_id="appReleaseLatest",
        summary="获取最新安卓安装包",
        responses={200: AppReleaseResponseSerializer},
    )
    def get(self, request: Request) -> Response:
        return Response(get_latest_release(request=request))


class AppReleaseDetailView(APIView):
    """无需登录查询指定安卓安装包版本。"""

    authentication_classes: ClassVar[list[type[BaseAuthentication]]] = []
    permission_classes: ClassVar[list[type[BasePermission]]] = [AllowAny]

    @extend_schema(
        auth=[],
        operation_id="appReleaseRetrieve",
        summary="获取指定安卓安装包版本",
        responses={200: AppReleaseResponseSerializer},
    )
    def get(self, request: Request, release_no: str) -> Response:
        return Response(get_release(release_no=release_no, request=request))


class AppReleaseDownloadView(APIView):
    """公开下载 APK 文件，支持最新版本和指定版本稳定链接。"""

    authentication_classes: ClassVar[list[type[BaseAuthentication]]] = []
    permission_classes: ClassVar[list[type[BasePermission]]] = [AllowAny]

    @extend_schema(
        auth=[],
        operation_id="appReleaseDownload",
        summary="下载安卓安装包",
        responses={200: OpenApiTypes.BINARY},
    )
    def get(self, request: Request, release_no: str | None = None) -> FileResponse:
        release = get_release_for_download(release_no=release_no)
        response = FileResponse(
            open_app_release(release),
            content_type=release.content_type,
            filename=release.file_name,
            as_attachment=True,
        )
        response["Cache-Control"] = "public, max-age=3600"
        response["X-Content-Type-Options"] = "nosniff"
        return response


class AppReleaseLatestDownloadView(AppReleaseDownloadView):
    """公开下载最新启用 APK 的稳定入口。"""

    @extend_schema(
        auth=[],
        operation_id="appReleaseLatestDownload",
        summary="下载最新安卓安装包",
        responses={200: OpenApiTypes.BINARY},
    )
    def get(self, request: Request) -> FileResponse:
        return super().get(request)


class AdminAppReleaseListView(APIView):
    """管理端查看和上传安卓安装包。"""

    authentication_classes: ClassVar[list[type[BaseAuthentication]]] = [
        AdminBearerTokenAuthentication
    ]
    permission_classes: ClassVar[list[type[BasePermission]]] = [IsAuthenticated]
    parser_classes: ClassVar[list[type]] = [MultiPartParser, FormParser]

    @extend_schema(
        operation_id="adminAppReleaseList",
        summary="查看安卓安装包发布",
        responses={200: AppReleaseListResponseSerializer},
    )
    def get(self, request: Request) -> Response:
        require_admin_permission(request.user, "admin.app_release.read")
        return Response(
            list_app_releases(
                request=request,
                page=_integer_query(request, "page", 1, 1, 10_000),
                page_size=_integer_query(request, "page_size", 20, 1, 100),
            )
        )

    @extend_schema(
        operation_id="adminAppReleaseCreate",
        summary="上传安卓安装包",
        description="上传 APK 并生成稳定下载链接；同 Idempotency-Key 同请求返回同一发布记录。",
        request=AppReleaseUploadRequestSerializer,
        responses={201: AppReleaseResponseSerializer, 200: AppReleaseResponseSerializer},
        parameters=[
            OpenApiParameter(
                "Idempotency-Key",
                location=OpenApiParameter.HEADER,
                type=str,
                required=False,
                description="重复上传同一 APK 发布时使用的幂等键",
            )
        ],
    )
    def post(self, request: Request) -> Response:
        require_admin_permission(request.user, "admin.app_release.write")
        serializer = AppReleaseUploadRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        payload = dict(serializer.validated_data)
        uploaded = payload.pop("file")
        result, reused = create_app_release(
            operator=request.user,
            uploaded=uploaded,
            payload=payload,
            idempotency_key=request.headers.get("Idempotency-Key"),
            request=request,
        )
        return Response(result, status=200 if reused else 201)


class AdminAppReleaseDetailView(APIView):
    """管理端查看和修改安卓安装包发布状态。"""

    authentication_classes: ClassVar[list[type[BaseAuthentication]]] = [
        AdminBearerTokenAuthentication
    ]
    permission_classes: ClassVar[list[type[BasePermission]]] = [IsAuthenticated]

    @extend_schema(
        operation_id="adminAppReleaseRetrieve",
        summary="查看指定安卓安装包发布",
        responses={200: AppReleaseResponseSerializer},
    )
    def get(self, request: Request, release_no: str) -> Response:
        require_admin_permission(request.user, "admin.app_release.read")
        return Response(get_release(release_no=release_no, request=request))

    @extend_schema(
        operation_id="adminAppReleaseUpdate",
        summary="修改安卓安装包发布状态",
        request=AppReleaseUpdateRequestSerializer,
        responses={200: AppReleaseResponseSerializer},
    )
    def patch(self, request: Request, release_no: str) -> Response:
        require_admin_permission(request.user, "admin.app_release.write")
        serializer = AppReleaseUpdateRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(
            update_app_release(
                operator=request.user,
                release_no=release_no,
                payload=dict(serializer.validated_data),
            )
        )
