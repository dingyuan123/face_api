"""平台信息匹配金配置和解锁接口。"""

from __future__ import annotations

from typing import ClassVar

from drf_spectacular.utils import extend_schema
from rest_framework.authentication import BaseAuthentication
from rest_framework.permissions import AllowAny, BasePermission, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from backend.accounts.authentication import BearerTokenAuthentication
from backend.messaging.api.contact_unlock_serializers import (
    ContactUnlockConfigSerializer,
    ContactUnlockCreateRequestSerializer,
    ContactUnlockResponseSerializer,
    ContactUnlockStatusSerializer,
)
from backend.messaging.contact_unlock_services import (
    create_contact_unlock,
    get_contact_unlock,
    get_contact_unlock_status,
    get_unlock_config,
)


class ContactUnlockConfigView(APIView):
    """公开返回匹配金页面配置。"""

    authentication_classes: ClassVar[list[type[BaseAuthentication]]] = []
    permission_classes: ClassVar[list[type[BasePermission]]] = [AllowAny]

    @extend_schema(
        summary="获取信息匹配金配置",
        auth=[],
        responses={200: ContactUnlockConfigSerializer},
    )
    def get(self, request: Request) -> Response:
        return Response(get_unlock_config())


class ContactUnlockListCreateView(APIView):
    """创建信息匹配金解锁。"""

    authentication_classes: ClassVar[list[type[BaseAuthentication]]] = [BearerTokenAuthentication]
    permission_classes: ClassVar[list[type[BasePermission]]] = [IsAuthenticated]

    @extend_schema(
        summary="创建信息匹配金解锁",
        request=ContactUnlockCreateRequestSerializer,
        responses={200: ContactUnlockResponseSerializer, 201: ContactUnlockResponseSerializer},
    )
    def post(self, request: Request) -> Response:
        serializer = ContactUnlockCreateRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = create_contact_unlock(
            user=request.user,
            provider_public_id=str(serializer.validated_data["provider_public_id"]),
            payment_method=serializer.validated_data["payment_method"],
            idempotency_key=request.headers.get("Idempotency-Key"),
            request=request._request,
        )
        return Response(result, status=200 if result.get("reused") else 201)


class ContactUnlockStatusView(APIView):
    """查询当前用户是否已解锁指定服务者的长期沟通。"""

    authentication_classes: ClassVar[list[type[BaseAuthentication]]] = [BearerTokenAuthentication]
    permission_classes: ClassVar[list[type[BasePermission]]] = [IsAuthenticated]

    @extend_schema(
        summary="查询服务者沟通解锁状态",
        responses={200: ContactUnlockStatusSerializer},
    )
    def get(self, request: Request, provider_public_id: str) -> Response:
        return Response(
            get_contact_unlock_status(
                user=request.user,
                provider_public_id=str(provider_public_id),
            )
        )


class ContactUnlockDetailView(APIView):
    """查询匹配金解锁状态和联系方式。"""

    authentication_classes: ClassVar[list[type[BaseAuthentication]]] = [BearerTokenAuthentication]
    permission_classes: ClassVar[list[type[BasePermission]]] = [IsAuthenticated]

    @extend_schema(
        summary="查询信息匹配金解锁",
        responses={200: ContactUnlockResponseSerializer},
    )
    def get(self, request: Request, unlock_no: str) -> Response:
        return Response(
            get_contact_unlock(
                user=request.user,
                unlock_no=unlock_no,
                request=request._request,
            )
        )
