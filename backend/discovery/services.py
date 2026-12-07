"""首页服务者卡片聚合查询业务服务。"""

from __future__ import annotations

import math
from typing import Any

from django.conf import settings
from django.db.models import Count, Min, Q, Sum
from django.http import HttpRequest

from backend.catalog.models import ProviderService, ServiceCategory
from backend.common.errors import ERROR_MESSAGES, ErrorCode
from backend.common.exceptions import ApiError
from backend.content.models import Moment
from backend.locations.services import get_provider_location_coordinates
from backend.media.services import get_media_payloads, get_recent_media_payloads
from backend.providers.models import ProviderProfile
from backend.social.services import favorited_provider_ids


def _invalid(field: str, message: str) -> ApiError:
    return ApiError(
        ErrorCode.HOME_FEED_INVALID,
        ERROR_MESSAGES[ErrorCode.HOME_FEED_INVALID],
        status_code=400,
        details={field: message},
    )


def home_feed_queryset(
    *,
    city_code: str,
    category_code: str | None,
    sort: str,
):
    """构建只包含有已上架服务的服务者首页查询。"""

    allowed_sorts = {"RECOMMENDED", "NEWEST", "PRICE_ASC", "PRICE_DESC"}
    if sort not in allowed_sorts:
        raise _invalid("sort", "排序方式不存在")
    if (
        category_code
        and not ServiceCategory.objects.filter(
            code=category_code,
            is_active=True,
        ).exists()
    ):
        raise _invalid("category_code", "服务类目不存在或已停用")

    queryset = (
        ProviderProfile.objects.select_related("user", "user__profile")
        .prefetch_related(
            "photo_links",
            "category_links",
            "user__provider_applications",
            "user__identity_verifications",
            "user__provider_services__gallery_links",
            "user__moments__media_links",
        )
        .annotate(
            online_service_count=Count(
                "user__provider_services",
                filter=Q(
                    user__provider_services__status=ProviderService.Status.ONLINE,
                    user__provider_services__deleted_at__isnull=True,
                ),
                distinct=True,
            ),
            min_price=Min(
                "user__provider_services__price_amount_minor",
                filter=Q(
                    user__provider_services__status=ProviderService.Status.ONLINE,
                    user__provider_services__deleted_at__isnull=True,
                ),
            ),
            sold_count=Sum(
                "user__provider_services__sold_count",
                filter=Q(
                    user__provider_services__status=ProviderService.Status.ONLINE,
                    user__provider_services__deleted_at__isnull=True,
                ),
            ),
        )
        .filter(
            user__provider_enabled=True,
            user__provider_status="APPROVED",
            user__profile__city_code=city_code,
            online_service_count__gt=0,
        )
    )
    if category_code:
        queryset = queryset.filter(
            user__provider_services__status=ProviderService.Status.ONLINE,
            user__provider_services__deleted_at__isnull=True,
            user__provider_services__category_id=category_code,
        )
    ordering = {
        "RECOMMENDED": ("-online_service_count", "-sold_count", "-updated_at", "-id"),
        "NEWEST": ("-updated_at", "-id"),
        "PRICE_ASC": ("min_price", "id"),
        "PRICE_DESC": ("-min_price", "-id"),
    }[sort]
    return queryset.order_by(*ordering)


def _related_media_ids(profile: ProviderProfile) -> list[str]:
    media_ids = [link.media_id for link in profile.photo_links.all()]
    media_ids.extend(
        media_id
        for moment in profile.user.moments.all()
        if moment.status == Moment.Status.PUBLISHED and not moment.deleted_at
        for media_id in [
            moment.cover_media_id,
            *(link.media_id for link in moment.media_links.all()),
        ]
        if media_id
    )
    media_ids.extend(
        media_id
        for application in profile.user.provider_applications.all()
        for media_id in application.life_photo_media_ids
    )
    for service in profile.user.provider_services.all():
        if service.status != ProviderService.Status.ONLINE or service.deleted_at:
            continue
        media_ids.append(service.cover_media_id)
        media_ids.extend(link.media_id for link in service.gallery_links.all())
    if profile.avatar_media_id:
        media_ids.append(profile.avatar_media_id)
    return list(dict.fromkeys(media_ids))


def home_card_payload(
    profile: ProviderProfile,
    request: HttpRequest | None = None,
    viewer_coordinates: tuple[float, float] | None = None,
    is_favorited: bool = False,
) -> dict[str, Any]:
    """生成首页服务者卡片，照片只返回最近 3 到 5 张相关媒体。"""

    user = profile.user
    user_profile = getattr(user, "profile", None)
    online_services = [
        service
        for service in user.provider_services.all()
        if service.status == ProviderService.Status.ONLINE and not service.deleted_at
    ]
    avatar_media = (
        get_media_payloads([profile.avatar_media_id], request) if profile.avatar_media_id else []
    )
    recent_media = get_recent_media_payloads(
        _related_media_ids(profile),
        request,
        limit=settings.HOME_FEED_RECENT_PHOTO_COUNT,
    )
    verification = {
        "real_name_status": "NOT_SUBMITTED",
        "face_status": "NOT_SUBMITTED",
    }
    for item in user.identity_verifications.all():
        if item.verification_type == "REAL_NAME":
            verification["real_name_status"] = item.status
        if item.verification_type == "FACE":
            verification["face_status"] = item.status
    distance_km = None
    distance_text = None
    provider_coordinates = get_provider_location_coordinates(user)
    if viewer_coordinates and provider_coordinates:
        distance_m = _distance_meters(
            viewer_coordinates[0],
            viewer_coordinates[1],
            provider_coordinates[0],
            provider_coordinates[1],
        )
        distance_km = round(distance_m / 1000, 1)
        distance_text = f"{distance_km:.1f}公里"
    return {
        "provider_public_id": str(user.public_id),
        "provider": {
            "nickname": profile.nickname,
            "age": user_profile.age if user_profile else None,
            "gender": user_profile.gender if user_profile else None,
            "height_cm": user_profile.height_cm if user_profile else None,
            "occupation": user_profile.occupation if user_profile else "",
            "city_code": user_profile.city_code if user_profile else None,
            "signature": profile.signature,
            "avatar_media": avatar_media[0] if avatar_media else None,
        },
        "category_codes": [link.category_code for link in profile.category_links.all()],
        "recent_photo_media": recent_media,
        "recent_photo_count": len(recent_media),
        "services": [
            {
                "id": str(service.public_id),
                "title": service.title,
                "category_code": service.category.code,
                "price": {
                    "currency": service.currency,
                    "amount_minor": service.price_amount_minor,
                },
                "duration_minutes": service.duration_minutes,
            }
            for service in online_services[: settings.HOME_FEED_SERVICE_COUNT]
        ],
        "verification": verification,
        "online_status": "UNKNOWN",
        "distance_km": distance_km,
        "distance_text": distance_text,
        "rating": None,
        "viewer_state": {
            "is_favorited": is_favorited,
        },
    }


def home_feed_payloads(
    profiles: list[ProviderProfile],
    request: HttpRequest | None = None,
    viewer_coordinates: tuple[float, float] | None = None,
    viewer: Any | None = None,
) -> list[dict[str, Any]]:
    """为当前页服务者生成首页卡片。"""
    favorite_provider_ids = favorited_provider_ids(
        viewer=viewer,
        provider_public_ids=[profile.user.public_id for profile in profiles],
    )
    return [
        home_card_payload(
            profile,
            request,
            viewer_coordinates=viewer_coordinates,
            is_favorited=str(profile.user.public_id) in favorite_provider_ids,
        )
        for profile in profiles
    ]


def _distance_meters(
    latitude_a: float,
    longitude_a: float,
    latitude_b: float,
    longitude_b: float,
) -> int:
    """计算首页卡片与浏览者之间的直线距离，单位为米。"""

    earth_radius_m = 6_371_008.8
    latitude_a_rad = math.radians(latitude_a)
    latitude_b_rad = math.radians(latitude_b)
    latitude_delta = latitude_b_rad - latitude_a_rad
    longitude_delta = math.radians(longitude_b - longitude_a)
    value = (
        math.sin(latitude_delta / 2) ** 2
        + math.cos(latitude_a_rad) * math.cos(latitude_b_rad) * math.sin(longitude_delta / 2) ** 2
    )
    return round(earth_radius_m * 2 * math.atan2(math.sqrt(value), math.sqrt(1 - value)))
