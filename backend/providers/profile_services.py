"""服务者资料查询、修改和媒体引用业务服务。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models.functions import Lower
from django.http import HttpRequest
from django.utils import timezone

from backend.accounts.models import User
from backend.catalog.models import ProviderTag, ServiceCategory
from backend.common.crypto import decrypt_text, encrypt_text
from backend.common.errors import ERROR_MESSAGES, ErrorCode
from backend.common.exceptions import ApiError
from backend.media.services import (
    CONTACT_QR,
    PROVIDER_APPLICATION_AVATAR,
    PROVIDER_APPLICATION_LIFE_PHOTO,
    PROVIDER_PROFILE_AVATAR,
    PROVIDER_PROFILE_PHOTO,
    USER_PROFILE_AVATAR,
    get_available_media_for_purposes,
    get_media_payloads,
    mark_media_referenced,
)
from backend.providers.models import (
    ProviderApplication,
    ProviderProfile,
    ProviderProfileCategory,
    ProviderProfileMedia,
    ProviderProfileTag,
)


def get_provider_avatar_media_id(user: User) -> str | None:
    """返回服务者资料头像，资料未填写时回退最近申请头像。"""

    profile = ProviderProfile.objects.filter(user=user).first()
    if profile and profile.avatar_media_id:
        return profile.avatar_media_id
    application = ProviderApplication.objects.filter(user=user).order_by("-submitted_at").first()
    return application.avatar_media_id if application else None


@dataclass(frozen=True)
class ProviderProfileUpdateResult:
    """服务者资料修改结果。"""

    profile: ProviderProfile
    changed: bool


def _invalid(field: str, message: str) -> ApiError:
    return ApiError(
        ErrorCode.PROVIDER_PROFILE_INVALID,
        ERROR_MESSAGES[ErrorCode.PROVIDER_PROFILE_INVALID],
        status_code=400,
        details={field: message},
    )


def require_provider_enabled(user: User) -> None:
    """校验当前用户已开通服务者业务权限。"""

    if not user.provider_enabled or user.provider_status != User.ProviderStatus.APPROVED:
        raise ApiError(
            ErrorCode.PROVIDER_NOT_ENABLED,
            ERROR_MESSAGES[ErrorCode.PROVIDER_NOT_ENABLED],
            status_code=403,
        )


def validate_provider_profile_payload(
    user: User,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """校验服务者资料、类目、标签和媒体引用。"""

    normalized = dict(payload)
    if "nickname" in normalized:
        nickname = str(normalized["nickname"]).strip()
        if not 1 <= len(nickname) <= 30:
            raise _invalid("nickname", "昵称长度必须在 1 到 30 之间")
        if (
            ProviderProfile.objects.annotate(lower_nickname=Lower("nickname"))
            .filter(lower_nickname=nickname.lower())
            .exclude(user=user)
            .exists()
        ):
            raise _invalid("nickname", "服务者昵称已被使用")
        normalized["nickname"] = nickname
    if "signature" in normalized:
        signature = str(normalized["signature"]).strip()
        if len(signature) > 100:
            raise _invalid("signature", "个性签名不能超过 100 个字符")
        normalized["signature"] = signature
    if "gender" in normalized and normalized["gender"] not in {None, "MALE", "FEMALE"}:
        raise _invalid("gender", "性别只能是 MALE 或 FEMALE")
    if "age" in normalized and normalized["age"] is not None:
        age = normalized["age"]
        if not 18 <= age <= 40:
            raise _invalid("age", "年龄必须在 18 到 40 之间")
    if "height_cm" in normalized and normalized["height_cm"] is not None:
        height_cm = normalized["height_cm"]
        if not 100 <= height_cm <= 250:
            raise _invalid("height_cm", "身高必须在 100 到 250 厘米之间")
    if "occupation" in normalized:
        occupation = str(normalized["occupation"]).strip()
        if len(occupation) > 50:
            raise _invalid("occupation", "职业不能超过 50 个字符")
        normalized["occupation"] = occupation
    if "accept_orders" in normalized and not isinstance(
        normalized["accept_orders"],
        bool,
    ):
        raise _invalid("accept_orders", "接单开关必须是布尔值")
    if "introduction" in normalized:
        introduction = str(normalized["introduction"]).strip()
        if (
            not settings.PROVIDER_APPLICATION_INTRODUCTION_MIN_LENGTH
            <= len(introduction)
            <= (settings.PROVIDER_APPLICATION_INTRODUCTION_MAX_LENGTH)
        ):
            raise _invalid(
                "introduction",
                "个人介绍长度必须在 "
                f"{settings.PROVIDER_APPLICATION_INTRODUCTION_MIN_LENGTH} 到 "
                f"{settings.PROVIDER_APPLICATION_INTRODUCTION_MAX_LENGTH} 之间",
            )
        normalized["introduction"] = introduction
    if "wechat_id" in normalized:
        wechat_id = str(normalized["wechat_id"] or "").strip()
        if wechat_id and not 5 <= len(wechat_id) <= 64:
            raise _invalid("wechat_id", "微信号必须为 5 到 64 个字符")
        normalized["wechat_id"] = wechat_id
    if "wechat_qr_media_id" in normalized:
        wechat_qr_media_id = str(normalized["wechat_qr_media_id"] or "").strip()
        if wechat_qr_media_id:
            get_available_media_for_purposes(
                user=user,
                purposes={CONTACT_QR},
                media_ids=[wechat_qr_media_id],
            )
        normalized["wechat_qr_media_id"] = wechat_qr_media_id
    if normalized.get("avatar_media_id"):
        get_available_media_for_purposes(
            user=user,
            purposes={
                USER_PROFILE_AVATAR,
                PROVIDER_PROFILE_AVATAR,
                PROVIDER_APPLICATION_AVATAR,
            },
            media_ids=[str(normalized["avatar_media_id"])],
        )
    if "photo_media_ids" in normalized:
        photo_ids = normalized["photo_media_ids"]
        if not isinstance(photo_ids, list):
            raise _invalid("photo_media_ids", "照片墙必须是媒体 ID 列表")
        normalized_photos = [str(item).strip() for item in photo_ids]
        if not 3 <= len(normalized_photos) <= 9:
            raise _invalid("photo_media_ids", "照片墙必须为 3 到 9 张")
        if len(set(normalized_photos)) != len(normalized_photos):
            raise _invalid("photo_media_ids", "照片墙媒体不能重复")
        get_available_media_for_purposes(
            user=user,
            purposes={
                PROVIDER_PROFILE_PHOTO,
                PROVIDER_APPLICATION_LIFE_PHOTO,
            },
            media_ids=normalized_photos,
        )
        normalized["photo_media_ids"] = normalized_photos
    if "category_codes" in normalized:
        category_codes = normalized["category_codes"]
        if not isinstance(category_codes, list) or not category_codes:
            raise _invalid("category_codes", "至少选择一个服务类目")
        normalized_categories = [str(code).strip() for code in category_codes]
        if len(set(normalized_categories)) != len(normalized_categories):
            raise _invalid("category_codes", "服务类目不能重复")
        if ServiceCategory.objects.filter(
            code__in=normalized_categories,
            is_active=True,
        ).count() != len(normalized_categories):
            raise _invalid("category_codes", "服务类目不存在或已停用")
        normalized["category_codes"] = normalized_categories
    if "tag_codes" in normalized:
        tag_codes = normalized["tag_codes"]
        if not isinstance(tag_codes, list):
            raise _invalid("tag_codes", "服务者标签必须是代码列表")
        normalized_tags = [str(code).strip() for code in tag_codes]
        if len(normalized_tags) > 8:
            raise _invalid("tag_codes", "最多选择 8 个服务者标签")
        if len(set(normalized_tags)) != len(normalized_tags):
            raise _invalid("tag_codes", "服务者标签不能重复")
        if ProviderTag.objects.filter(code__in=normalized_tags, is_active=True).count() != len(
            normalized_tags
        ):
            raise _invalid("tag_codes", "服务者标签不存在或已停用")
        normalized["tag_codes"] = normalized_tags
    return normalized


def _category_codes(profile: ProviderProfile) -> list[str]:
    return [link.category_code for link in profile.category_links.all().order_by("id")]


def _tag_codes(profile: ProviderProfile) -> list[str]:
    return [link.tag_code for link in profile.tag_links.all().order_by("sort_order", "id")]


def provider_category_payloads(profile: ProviderProfile | None) -> list[dict[str, Any]]:
    """返回服务者资料类目代码和中文展示信息。"""
    if profile is None:
        return []
    codes = _category_codes(profile)
    categories = ServiceCategory.objects.in_bulk(codes, field_name="code")
    return [
        {
            "code": code,
            "name": categories[code].name if code in categories else None,
            "sort_order": categories[code].sort_order if code in categories else 0,
            "is_missing": code not in categories,
        }
        for code in codes
    ]


def provider_tag_payloads(profile: ProviderProfile | None) -> list[dict[str, Any]]:
    """返回服务者资料标签代码和中文展示信息。"""
    if profile is None:
        return []
    codes = _tag_codes(profile)
    tags = ProviderTag.objects.in_bulk(codes, field_name="code")
    return [
        {
            "code": code,
            "name": tags[code].name if code in tags else None,
            "category": tags[code].category if code in tags else "",
            "sort_order": tags[code].sort_order if code in tags else 0,
            "is_missing": code not in tags,
        }
        for code in codes
    ]


def sync_provider_display_fields(
    *,
    user: User,
    nickname: str | None = None,
    signature: str | None = None,
    avatar_media_id: str | None = None,
) -> ProviderProfile | None:
    """把共享展示字段同步到已存在的服务者资料。"""

    profile = ProviderProfile.objects.filter(user=user).first()
    if profile is None:
        return None
    changed_fields = {}
    if nickname is not None and profile.nickname != nickname:
        changed_fields["nickname"] = nickname
    if signature is not None and profile.signature != signature:
        changed_fields["signature"] = signature
    if avatar_media_id is not None and profile.avatar_media_id != avatar_media_id:
        changed_fields["avatar_media_id"] = avatar_media_id
    if not changed_fields:
        return profile
    for field_name, value in changed_fields.items():
        setattr(profile, field_name, value)
    profile.version += 1
    profile.save()
    return profile


def initialize_provider_profile_from_application(
    application: ProviderApplication,
) -> ProviderProfile:
    """审核通过后从申请和共享用户资料初始化服务者资料。"""

    from backend.profiles.models import UserProfile
    from backend.profiles.services import sync_user_display_fields

    user = application.user
    user_profile = UserProfile.objects.filter(user=user).first()
    nickname = (user_profile.nickname if user_profile else "") or (
        f"服务者{str(user.public_id)[-8:].upper()}"
    )
    signature = user_profile.signature if user_profile else ""
    avatar_media_id = application.avatar_media_id or (
        user_profile.avatar_media_id if user_profile else None
    )
    wechat_id_encrypted = application.wechat_id_encrypted
    wechat_qr_media_id = application.wechat_qr_media_id
    gender = application.gender or (user_profile.gender if user_profile else None)
    age = (
        application.age
        if application.age is not None
        else (user_profile.age if user_profile else None)
    )
    height_cm = (
        application.height_cm
        if application.height_cm is not None
        else (user_profile.height_cm if user_profile else None)
    )
    occupation = application.occupation or (user_profile.occupation if user_profile else "")
    sync_user_display_fields(
        user=user,
        nickname=nickname,
        signature=signature,
        avatar_media_id=avatar_media_id,
        gender=gender,
        age=age,
        height_cm=height_cm,
        occupation=occupation,
    )
    profile, created = ProviderProfile.objects.get_or_create(
        user=user,
        defaults={
            "nickname": nickname,
            "signature": signature,
            "introduction": application.introduction,
            "avatar_media_id": avatar_media_id,
            "wechat_id_encrypted": wechat_id_encrypted,
            "wechat_qr_media_id": wechat_qr_media_id,
            "wechat_updated_at": timezone.now()
            if wechat_id_encrypted or wechat_qr_media_id
            else None,
        },
    )
    if not created:
        changed_fields: dict[str, Any] = {}
        if application.wechat_id_encrypted and (
            profile.wechat_id_encrypted != application.wechat_id_encrypted
        ):
            changed_fields["wechat_id_encrypted"] = application.wechat_id_encrypted
        if application.wechat_qr_media_id and (
            profile.wechat_qr_media_id != application.wechat_qr_media_id
        ):
            changed_fields["wechat_qr_media_id"] = application.wechat_qr_media_id
        if application.introduction and profile.introduction != application.introduction:
            changed_fields["introduction"] = application.introduction
        if application.avatar_media_id and not profile.avatar_media_id:
            changed_fields["avatar_media_id"] = application.avatar_media_id
        if changed_fields:
            if "wechat_id_encrypted" in changed_fields or "wechat_qr_media_id" in changed_fields:
                changed_fields["wechat_updated_at"] = timezone.now()
            for field_name, value in changed_fields.items():
                setattr(profile, field_name, value)
            profile.version += 1
            profile.save()
    if not profile.photo_links.exists():
        ProviderProfileMedia.objects.bulk_create(
            [
                ProviderProfileMedia(
                    profile=profile,
                    media_id=media_id,
                    position=position,
                )
                for position, media_id in enumerate(application.life_photo_media_ids)
            ]
        )
        if application.life_photo_media_ids:
            mark_media_referenced(application.life_photo_media_ids)
    return profile


def provider_profile_payload(
    user: User,
    request: HttpRequest | None = None,
) -> dict[str, Any]:
    """返回当前服务者资料安全摘要。"""

    require_provider_enabled(user)
    user_profile = getattr(user, "profile", None)
    profile = (
        ProviderProfile.objects.filter(user=user)
        .prefetch_related("category_links", "tag_links", "photo_links")
        .first()
    )
    if profile is None:
        application_avatar_id = (
            ProviderApplication.objects.filter(user=user)
            .order_by("-submitted_at")
            .values_list("avatar_media_id", flat=True)
            .first()
        )
        avatar_media = (
            get_media_payloads([application_avatar_id], request) if application_avatar_id else []
        )
        return {
            "version": 0,
            "nickname": None,
            "signature": "",
            "introduction": "",
            "gender": None,
            "age": None,
            "height_cm": None,
            "occupation": "",
            "accept_orders": True,
            "avatar_media": avatar_media[0] if avatar_media else None,
            "photo_media": [],
            "category_codes": [],
            "tag_codes": [],
            "categories": [],
            "tags": [],
            "wechat_id": None,
            "wechat_qr_media": None,
            "wechat_contact_configured": False,
            "wechat_qr_configured": False,
            "updated_at": None,
        }
    avatar_media_id = profile.avatar_media_id
    if not avatar_media_id:
        avatar_media_id = (
            ProviderApplication.objects.filter(user=user)
            .order_by("-submitted_at")
            .values_list("avatar_media_id", flat=True)
            .first()
        )
    avatar_media = get_media_payloads([avatar_media_id], request) if avatar_media_id else []
    photo_ids = [link.media_id for link in profile.photo_links.all().order_by("position", "id")]
    return {
        "version": profile.version,
        "nickname": profile.nickname,
        "signature": profile.signature,
        "introduction": profile.introduction,
        "gender": user_profile.gender if user_profile else None,
        "age": user_profile.age if user_profile else None,
        "height_cm": user_profile.height_cm if user_profile else None,
        "occupation": user_profile.occupation if user_profile else "",
        "accept_orders": profile.accept_orders,
        "avatar_media": avatar_media[0] if avatar_media else None,
        "photo_media": get_media_payloads(photo_ids, request),
        "category_codes": _category_codes(profile),
        "tag_codes": _tag_codes(profile),
        "categories": provider_category_payloads(profile),
        "tags": provider_tag_payloads(profile),
        "wechat_id": decrypt_text(profile.wechat_id_encrypted)
        if profile.wechat_id_encrypted
        else None,
        "wechat_qr_media": (
            get_media_payloads([profile.wechat_qr_media_id], request)[0]
            if profile.wechat_qr_media_id
            else None
        ),
        "wechat_contact_configured": bool(
            profile.wechat_id_encrypted or profile.wechat_qr_media_id
        ),
        "wechat_qr_configured": bool(profile.wechat_qr_media_id),
        "updated_at": profile.updated_at,
    }


def update_provider_profile(
    *,
    user: User,
    payload: dict[str, Any],
    expected_version: int,
) -> ProviderProfileUpdateResult:
    """使用乐观锁创建或更新服务者资料。"""

    require_provider_enabled(user)
    payload = validate_provider_profile_payload(user, payload)
    try:
        with transaction.atomic():
            profile = ProviderProfile.objects.select_for_update().filter(user=user).first()
            current_version = profile.version if profile else 0
            if current_version != expected_version:
                raise ApiError(
                    ErrorCode.PROVIDER_PROFILE_VERSION_CONFLICT,
                    ERROR_MESSAGES[ErrorCode.PROVIDER_PROFILE_VERSION_CONFLICT],
                    status_code=409,
                )
            wechat_fields: dict[str, Any] = {}
            if "wechat_id" in payload:
                wechat_id_value = str(payload["wechat_id"] or "").strip()
                wechat_fields["wechat_id_encrypted"] = (
                    encrypt_text(wechat_id_value) if wechat_id_value else ""
                )
            if "wechat_qr_media_id" in payload:
                wechat_fields["wechat_qr_media_id"] = str(
                    payload["wechat_qr_media_id"] or ""
                ).strip()
            if wechat_fields:
                wechat_fields["wechat_updated_at"] = timezone.now()

            changed_fields = {
                key: value
                for key, value in {**payload, **wechat_fields}.items()
                if key
                not in {
                    "category_codes",
                    "tag_codes",
                    "photo_media_ids",
                    "gender",
                    "age",
                    "height_cm",
                    "occupation",
                    "wechat_id",
                }
                and (profile is None or getattr(profile, key, None) != value)
            }
            relation_changed = any(
                key in payload
                for key in {
                    "category_codes",
                    "tag_codes",
                    "photo_media_ids",
                    "gender",
                    "age",
                    "height_cm",
                    "occupation",
                    "wechat_id",
                    "wechat_qr_media_id",
                }
            )
            if profile is None:
                required = {
                    "nickname",
                    "introduction",
                    "category_codes",
                    "photo_media_ids",
                }
                missing = sorted(required - payload.keys())
                if missing:
                    raise _invalid(
                        "required_fields",
                        f"首次创建服务者资料必须提供: {', '.join(missing)}",
                    )
                profile = ProviderProfile.objects.create(
                    user=user,
                    nickname=payload.get("nickname", ""),
                    signature=payload.get("signature", ""),
                    introduction=payload.get("introduction", ""),
                    avatar_media_id=payload.get("avatar_media_id"),
                    wechat_id_encrypted=wechat_fields.get("wechat_id_encrypted", ""),
                    wechat_qr_media_id=wechat_fields.get("wechat_qr_media_id", ""),
                    wechat_updated_at=wechat_fields.get("wechat_updated_at"),
                )
                changed = True
            else:
                changed = bool(changed_fields or relation_changed)
                if changed:
                    for field_name, value in changed_fields.items():
                        setattr(profile, field_name, value)
                    profile.version += 1
                    profile.save()

            if "category_codes" in payload:
                profile.category_links.all().delete()
                ProviderProfileCategory.objects.bulk_create(
                    [
                        ProviderProfileCategory(profile=profile, category_code=code)
                        for code in payload["category_codes"]
                    ]
                )
            if "tag_codes" in payload:
                profile.tag_links.all().delete()
                ProviderProfileTag.objects.bulk_create(
                    [
                        ProviderProfileTag(profile=profile, tag_code=code, sort_order=order)
                        for order, code in enumerate(payload["tag_codes"])
                    ]
                )
            if "photo_media_ids" in payload:
                profile.photo_links.all().delete()
                ProviderProfileMedia.objects.bulk_create(
                    [
                        ProviderProfileMedia(profile=profile, media_id=media_id, position=order)
                        for order, media_id in enumerate(payload["photo_media_ids"])
                    ]
                )
                mark_media_referenced(payload["photo_media_ids"])
            if payload.get("avatar_media_id"):
                mark_media_referenced([payload["avatar_media_id"]])
            if payload.get("wechat_qr_media_id"):
                mark_media_referenced([payload["wechat_qr_media_id"]])
            if any(key in payload for key in {"nickname", "signature", "avatar_media_id"}):
                from backend.profiles.services import sync_user_display_fields

                sync_user_display_fields(
                    user=user,
                    nickname=payload.get("nickname"),
                    signature=payload.get("signature"),
                    avatar_media_id=payload.get("avatar_media_id"),
                    gender=payload.get("gender"),
                    age=payload.get("age"),
                    height_cm=payload.get("height_cm"),
                    occupation=payload.get("occupation"),
                )
            return ProviderProfileUpdateResult(profile=profile, changed=changed)
    except IntegrityError as exc:
        raise _invalid("nickname", "服务者昵称已被使用") from exc


def get_provider_profile(user: User) -> ProviderProfile:
    """返回已存在的服务者资料，服务创建时必须先完成资料。"""

    profile = ProviderProfile.objects.filter(user=user).first()
    if profile is None:
        raise ApiError(
            ErrorCode.PROVIDER_PROFILE_NOT_FOUND,
            ERROR_MESSAGES[ErrorCode.PROVIDER_PROFILE_NOT_FOUND],
            status_code=404,
        )
    return profile
