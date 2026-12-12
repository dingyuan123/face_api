from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from backend.accounts.models import AuthToken, User
from backend.accounts.services import _token_raw, hash_token
from backend.catalog.models import (
    ProviderService,
    ServiceProjectGalleryMedia,
    ServiceProjectTag,
    ServiceScenario,
)
from backend.common.crypto import decrypt_text
from backend.media.models import MediaAsset
from backend.providers.models import ProviderApplication, ProviderProfile

pytestmark = pytest.mark.django_db


def create_user(phone_hash: str, *, is_staff: bool = False, provider: bool = True) -> User:
    return User.objects.create(
        phone_hash=phone_hash,
        phone_masked="138****8000",
        is_staff=is_staff,
        initial_role_selected=True,
        primary_role=User.InitialRole.PROVIDER if provider else User.InitialRole.USER,
        default_workspace=User.Workspace.PROVIDER_WORKSPACE
        if provider
        else User.Workspace.USER_HOME,
        provider_status=User.ProviderStatus.APPROVED
        if provider
        else User.ProviderStatus.NOT_SUBMITTED,
        provider_enabled=provider,
    )


def auth_headers(user: User) -> dict[str, str]:
    token_id = uuid.uuid4()
    raw_token = _token_raw(AuthToken.TokenType.ACCESS, token_id)
    AuthToken.objects.create(
        public_id=token_id,
        user=user,
        token_type=AuthToken.TokenType.ACCESS,
        token_hash=hash_token(raw_token),
        expires_at=timezone.now() + timedelta(hours=1),
    )
    return {"HTTP_AUTHORIZATION": f"Bearer {raw_token}"}


def create_media(user: User, purpose: str, marker: str) -> str:
    media_id = str(uuid.uuid4())
    MediaAsset.objects.create(
        public_id=media_id,
        owner=user,
        purpose=purpose,
        storage_key=f"test/{user.id}/{purpose}/{marker}",
        content_type="image/jpeg",
        extension="jpg",
        byte_size=1024,
        width=800,
        height=800,
        sha256=f"{marker:0<64}",
        request_fingerprint=f"{marker:0<64}",
    )
    return media_id


def create_provider_profile(client: APIClient, user: User) -> dict:
    avatar = create_media(user, MediaAsset.Purpose.PROVIDER_PROFILE_AVATAR, "avatar")
    photos = [
        create_media(user, MediaAsset.Purpose.PROVIDER_PROFILE_PHOTO, f"photo-{index}")
        for index in range(3)
    ]
    response = client.patch(
        reverse("v1:provider-profile-me"),
        {
            "expected_version": 0,
            "nickname": "服务者",
            "signature": "耐心细致",
            "introduction": "擅长台球基础教学和轻松陪练，适合新手入门练习。",
            "gender": "MALE",
            "age": 28,
            "height_cm": 178,
            "occupation": "台球教练",
            "avatar_media_id": avatar,
            "photo_media_ids": photos,
            "category_codes": ["SPORT"],
            "tag_codes": ["PENDING_TEACHING", "FRIENDLY"],
        },
        format="json",
        **auth_headers(user),
    )
    assert response.status_code == 200
    return response.json()["data"]


def create_service_body(user: User) -> dict:
    return {
        "title": "台球助教 · 新手体验",
        "category_code": "SPORT",
        "currency": "CNY",
        "price_amount_minor": 6800,
        "duration_minutes": 60,
        "introduction": "适合新手学习基础动作。",
        "cover_media_id": create_media(user, MediaAsset.Purpose.PROVIDER_SERVICE_COVER, "cover"),
        "gallery_media_ids": [
            create_media(user, MediaAsset.Purpose.PROVIDER_SERVICE_GALLERY, "gallery-0"),
            create_media(user, MediaAsset.Purpose.PROVIDER_SERVICE_GALLERY, "gallery-1"),
        ],
        "tag_codes": ["BEGINNER", "PATIENT"],
        "location_type": "PUBLIC_PLACE",
    }


def test_provider_profile_and_service_options_are_configurable() -> None:
    client = APIClient()
    user = create_user("provider-config-user")
    profile = create_provider_profile(client, user)

    categories = client.get(reverse("v1:provider-service-categories"))
    service_tags = client.get(reverse("v1:provider-service-tags"))
    provider_tags = client.get(reverse("v1:provider-profile-tags"))

    assert profile["category_codes"] == ["SPORT"]
    assert categories.status_code == service_tags.status_code == provider_tags.status_code == 200
    assert "SPORT" in [item["code"] for item in categories.json()["data"]]
    assert "BEGINNER" in [item["code"] for item in service_tags.json()["data"]]
    assert "PENDING_TEACHING" in [item["code"] for item in provider_tags.json()["data"]]


def test_provider_profile_falls_back_to_application_avatar() -> None:
    client = APIClient()
    user = create_user("provider-application-avatar-user")
    avatar = create_media(
        user,
        MediaAsset.Purpose.PROVIDER_APPLICATION_AVATAR,
        "application-avatar",
    )
    ProviderApplication.objects.create(
        application_no=ProviderApplication.make_application_no(),
        user=user,
        status=ProviderApplication.Status.APPROVED,
        introduction="申请阶段已经上传头像。",
        real_name_encrypted="encrypted",
        id_card_encrypted="encrypted",
        id_card_hash="hash",
        avatar_media_id=avatar,
        life_photo_media_ids=[],
        request_fingerprint="fingerprint",
    )

    response = client.get(reverse("v1:provider-profile-me"), **auth_headers(user))

    assert response.status_code == 200
    assert response.json()["data"]["version"] == 0
    assert response.json()["data"]["avatar_media"]["media_id"] == avatar


def test_provider_profile_can_reuse_application_avatar_and_life_photos() -> None:
    client = APIClient()
    user = create_user("provider-application-media-user")
    avatar = create_media(
        user,
        MediaAsset.Purpose.PROVIDER_APPLICATION_AVATAR,
        "reuse-application-avatar",
    )
    photos = [
        create_media(
            user,
            MediaAsset.Purpose.PROVIDER_APPLICATION_LIFE_PHOTO,
            f"reuse-application-photo-{index}",
        )
        for index in range(3)
    ]
    ProviderApplication.objects.create(
        application_no=ProviderApplication.make_application_no(),
        user=user,
        status=ProviderApplication.Status.APPROVED,
        introduction="申请阶段已经上传头像和生活照。",
        real_name_encrypted="encrypted",
        id_card_encrypted="encrypted",
        id_card_hash="hash",
        avatar_media_id=avatar,
        life_photo_media_ids=photos,
        request_fingerprint="fingerprint",
    )

    response = client.patch(
        reverse("v1:provider-profile-me"),
        {
            "expected_version": 0,
            "nickname": "复用媒体",
            "introduction": "这里复用申请阶段上传的头像和生活照资料。",
            "avatar_media_id": avatar,
            "photo_media_ids": photos,
            "category_codes": ["SPORT"],
            "tag_codes": ["FRIENDLY"],
        },
        format="json",
        **auth_headers(user),
    )

    assert response.status_code == 200
    assert response.json()["data"]["avatar_media"]["media_id"] == avatar
    assert [item["media_id"] for item in response.json()["data"]["photo_media"]] == photos


def test_provider_profile_requires_complete_first_submission_and_is_versioned() -> None:
    client = APIClient()
    user = create_user("provider-profile-version-user")
    missing = client.patch(
        reverse("v1:provider-profile-me"),
        {"expected_version": 0, "nickname": "只填昵称"},
        format="json",
        **auth_headers(user),
    )
    created = create_provider_profile(client, user)
    stale = client.patch(
        reverse("v1:provider-profile-me"),
        {"expected_version": 0, "signature": "旧版本"},
        format="json",
        **auth_headers(user),
    )
    updated = client.patch(
        reverse("v1:provider-profile-me"),
        {"expected_version": 1, "signature": "新的签名"},
        format="json",
        **auth_headers(user),
    )

    assert missing.status_code == 400
    assert created["version"] == 1
    assert stale.status_code == 409
    assert updated.status_code == 200
    assert updated.json()["data"]["version"] == 2


def test_provider_profile_rejects_duplicate_nickname_and_invalid_media_rules() -> None:
    client = APIClient()
    first = create_user("provider-profile-first")
    second = create_user("provider-profile-second")
    create_provider_profile(client, first)
    avatar = create_media(second, MediaAsset.Purpose.PROVIDER_PROFILE_AVATAR, "second-avatar")
    photos = [
        create_media(second, MediaAsset.Purpose.PROVIDER_PROFILE_PHOTO, f"second-photo-{index}")
        for index in range(2)
    ]

    duplicate = client.patch(
        reverse("v1:provider-profile-me"),
        {
            "expected_version": 0,
            "nickname": "服务者",
            "introduction": "这是一个符合长度要求的服务者个人介绍，欢迎联系。",
            "avatar_media_id": avatar,
            "photo_media_ids": photos,
            "category_codes": ["SPORT"],
        },
        format="json",
        **auth_headers(second),
    )
    assert duplicate.status_code == 400
    assert duplicate.json()["code"] == "PROVIDER_PROFILE_INVALID"


def create_service_project_record(
    user: User, *, code: str = "PLATFORM_BILLIARDS"
) -> ServiceScenario:
    cover = create_media(user, MediaAsset.Purpose.PROVIDER_SERVICE_COVER, f"{code}-cover")
    gallery = [
        create_media(user, MediaAsset.Purpose.PROVIDER_SERVICE_GALLERY, f"{code}-gallery-0"),
        create_media(user, MediaAsset.Purpose.PROVIDER_SERVICE_GALLERY, f"{code}-gallery-1"),
    ]
    project = ServiceScenario.objects.create(
        code=code,
        title="台球助教 · 新手体验",
        category_id="SPORT",
        price_amount_minor=6800,
        duration_minutes=60,
        introduction="适合新手学习基础动作。",
        cover_media_id=cover,
    )
    ServiceProjectGalleryMedia.objects.bulk_create(
        [
            ServiceProjectGalleryMedia(project=project, media_id=media_id, position=position)
            for position, media_id in enumerate(gallery)
        ]
    )
    ServiceProjectTag.objects.create(project=project, tag_id="BEGINNER", position=0)
    return project


def test_provider_cannot_create_or_edit_service_content() -> None:
    client = APIClient()
    user = create_user("service-forbidden-user")
    create_provider_profile(client, user)
    project = create_service_project_record(user)

    self_created = client.post(
        reverse("v1:provider-services"),
        create_service_body(user),
        format="json",
        **auth_headers(user),
    )
    selected = client.post(
        reverse("v1:provider-service-project-select"),
        {"project_code": project.code},
        format="json",
        **auth_headers(user),
    )
    service_id = selected.json()["data"]["id"]
    edited = client.patch(
        reverse("v1:provider-service-detail", args=[service_id]),
        {
            "expected_version": 1,
            "title": "服务者不能修改",
            "category_code": "SPORT",
            "currency": "CNY",
            "price_amount_minor": 9900,
            "duration_minutes": 60,
            "introduction": "服务者不能修改平台项目内容。",
            "cover_media_id": project.cover_media_id,
            "gallery_media_ids": [
                link.media_id for link in project.gallery_links.all().order_by("position")
            ],
            "tag_codes": ["BEGINNER"],
            "location_type": "PUBLIC_PLACE",
        },
        format="json",
        **auth_headers(user),
    )

    assert self_created.status_code == 403
    assert self_created.json()["code"] == "SERVICE_CREATE_FORBIDDEN"
    assert selected.status_code == 201
    assert selected.json()["data"]["source_type"] == "PLATFORM_PROJECT"
    assert selected.json()["data"]["source_project_code"] == project.code
    assert selected.json()["data"]["status"] == "APPROVED"
    assert selected.json()["data"]["price_display"] == "68.00"
    assert edited.status_code == 403
    assert edited.json()["code"] == "SERVICE_EDIT_FORBIDDEN"


def test_platform_service_selection_is_idempotent_and_can_be_deselected() -> None:
    client = APIClient()
    user = create_user("service-selection-user")
    create_provider_profile(client, user)
    project = create_service_project_record(user, code="PLATFORM_MOVIE")

    first = client.post(
        reverse("v1:provider-service-project-select"),
        {"project_code": project.code},
        format="json",
        HTTP_IDEMPOTENCY_KEY="select-movie-1",
        **auth_headers(user),
    )
    replay = client.post(
        reverse("v1:provider-service-project-select"),
        {"project_code": project.code},
        format="json",
        HTTP_IDEMPOTENCY_KEY="select-movie-2",
        **auth_headers(user),
    )
    service_id = first.json()["data"]["id"]
    listing = client.get(
        f"{reverse('v1:provider-services')}?page=1&page_size=20",
        **auth_headers(user),
    )
    online = client.post(
        reverse("v1:provider-service-online", args=[service_id]),
        {"expected_version": 1},
        format="json",
        **auth_headers(user),
    )
    offline = client.post(
        reverse("v1:provider-service-offline", args=[service_id]),
        {"expected_version": 2},
        format="json",
        **auth_headers(user),
    )
    deselected = client.delete(
        f"{reverse('v1:provider-service-project-deselect', args=[service_id])}?expected_version=3",
        **auth_headers(user),
    )

    assert first.status_code == 201
    assert replay.status_code == 200
    assert replay.json()["data"]["id"] == service_id
    assert listing.json()["data"]["summary"]["total"] == 1
    assert online.json()["data"]["status"] == "ONLINE"
    assert offline.json()["data"]["status"] == "OFFLINE"
    assert deselected.status_code == 204
    assert not ProviderService.objects.filter(
        public_id=service_id,
        deleted_at__isnull=True,
    ).exists()


def test_public_service_detail_only_exposes_online_selected_service() -> None:
    client = APIClient()
    user = create_user("public-project-service-user")
    create_provider_profile(client, user)
    project = create_service_project_record(user, code="PLATFORM_PUBLIC")
    selected = client.post(
        reverse("v1:provider-service-project-select"),
        {"project_code": project.code},
        format="json",
        **auth_headers(user),
    )
    service_id = selected.json()["data"]["id"]

    hidden = client.get(reverse("v1:public-service-detail", args=[service_id]))
    ProviderService.objects.filter(public_id=service_id).update(
        status=ProviderService.Status.ONLINE
    )
    published = client.get(reverse("v1:public-service-detail", args=[service_id]))

    assert hidden.status_code == 404
    assert published.status_code == 200
    assert published.json()["data"]["source_project_code"] == project.code
    assert published.json()["data"]["pricing_unit"] == "SERVICE_UNIT"


def test_service_selection_rejects_unknown_or_inactive_project() -> None:
    client = APIClient()
    user = create_user("service-invalid-project-user")
    create_provider_profile(client, user)
    project = create_service_project_record(user, code="PLATFORM_INACTIVE")
    project.is_active = False
    project.save(update_fields=["is_active", "updated_at"])

    missing = client.post(
        reverse("v1:provider-service-project-select"),
        {"project_code": "NOT_EXISTS"},
        format="json",
        **auth_headers(user),
    )
    inactive = client.post(
        reverse("v1:provider-service-project-select"),
        {"project_code": project.code},
        format="json",
        **auth_headers(user),
    )

    assert missing.status_code == 400
    assert missing.json()["code"] == "SERVICE_OPTION_UNAVAILABLE"
    assert inactive.status_code == 400
    assert inactive.json()["code"] == "SERVICE_OPTION_UNAVAILABLE"


def test_provider_profile_and_user_profile_share_display_fields() -> None:
    client = APIClient()
    user = create_user("provider-shared-display-user")
    profile = create_provider_profile(client, user)

    from backend.profiles.models import UserProfile

    user_profile = UserProfile.objects.get(user=user)
    provider_profile = user.provider_profile
    assert user_profile.nickname == provider_profile.nickname == profile["nickname"]
    assert user_profile.signature == provider_profile.signature == profile["signature"]
    assert user_profile.avatar_media_id == provider_profile.avatar_media_id

    updated = client.patch(
        reverse("v1:provider-profile-me"),
        {
            "expected_version": profile["version"],
            "nickname": "统一昵称",
            "signature": "统一签名",
        },
        format="json",
        **auth_headers(user),
    )
    user_profile.refresh_from_db()
    provider_profile.refresh_from_db()

    assert updated.status_code == 200
    assert user_profile.nickname == provider_profile.nickname == "统一昵称"
    assert user_profile.signature == provider_profile.signature == "统一签名"

    user_profile_update = client.patch(
        reverse("v1:users-me-profile"),
        {
            "expected_version": user_profile.version,
            "nickname": "用户改名",
            "signature": "用户签名",
        },
        format="json",
        **auth_headers(user),
    )
    user_profile.refresh_from_db()
    provider_profile.refresh_from_db()

    assert user_profile_update.status_code == 200
    assert user_profile.nickname == provider_profile.nickname == "用户改名"
    assert user_profile.signature == provider_profile.signature == "用户签名"


def test_provider_profile_photo_wall_accepts_up_to_nine_photos() -> None:
    client = APIClient()
    user = create_user("provider-photo-wall-nine")
    profile = create_provider_profile(client, user)
    photos = [
        create_media(user, MediaAsset.Purpose.PROVIDER_PROFILE_PHOTO, f"nine-photo-{index}")
        for index in range(9)
    ]

    response = client.patch(
        reverse("v1:provider-profile-me"),
        {
            "expected_version": profile["version"],
            "photo_media_ids": photos,
        },
        format="json",
        **auth_headers(user),
    )

    assert response.status_code == 200
    assert len(response.json()["data"]["photo_media"]) == 9


def test_provider_profile_can_maintain_wechat_contact() -> None:
    client = APIClient()
    user = create_user("provider-wechat-user")
    profile = create_provider_profile(client, user)
    qr_media_id = create_media(user, MediaAsset.Purpose.CONTACT_QR, "wechat-qr")

    updated = client.patch(
        reverse("v1:provider-profile-me"),
        {
            "expected_version": profile["version"],
            "wechat_id": "jianmianliao_wechat",
            "wechat_qr_media_id": qr_media_id,
        },
        format="json",
        **auth_headers(user),
    )
    owner_view = client.get(
        reverse("v1:public-provider-profile", args=[user.public_id]),
        **auth_headers(user),
    )
    public_view = client.get(
        reverse("v1:public-provider-profile", args=[user.public_id]),
    )
    saved = ProviderProfile.objects.get(user=user)

    assert updated.status_code == 200
    assert updated.json()["data"]["wechat_contact_configured"] is True
    assert updated.json()["data"]["wechat_qr_configured"] is True
    assert decrypt_text(saved.wechat_id_encrypted) == "jianmianliao_wechat"
    assert saved.wechat_qr_media_id == qr_media_id
    assert owner_view.status_code == 200
    assert owner_view.json()["data"]["provider"]["wechat_id"] == "jianmianliao_wechat"
    assert owner_view.json()["data"]["provider"]["wechat_qr_media"]["media_id"] == qr_media_id
    assert owner_view.json()["data"]["provider"]["wechat_contact_configured"] is True
    assert owner_view.json()["data"]["provider"]["wechat_qr_configured"] is True
    assert public_view.status_code == 200
    assert public_view.json()["data"]["provider"]["wechat_id"] is None
    assert public_view.json()["data"]["provider"]["wechat_qr_media"] is None
    assert public_view.json()["data"]["provider"]["wechat_contact_configured"] is False
    assert public_view.json()["data"]["provider"]["wechat_qr_configured"] is False
