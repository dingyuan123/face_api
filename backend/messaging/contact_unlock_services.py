"""平台信息匹配金配置、支付解锁和长期联系会话业务服务。"""

from __future__ import annotations

import uuid
from typing import Any

from django.db import IntegrityError, transaction
from django.http import HttpRequest
from django.utils import timezone

from backend.accounts.models import User
from backend.adminops.platform_services import get_setting_value
from backend.common.crypto import decrypt_text, sensitive_fingerprint
from backend.common.errors import ERROR_MESSAGES, ErrorCode
from backend.common.exceptions import ApiError
from backend.media.services import get_media_payloads
from backend.messaging.models import ContactUnlock
from backend.messaging.services import (
    ensure_contact_unlock_contact_message,
    ensure_contact_unlock_conversation,
)
from backend.payments.models import Payment
from backend.payments.services import (
    charge_wallet_for_order,
    create_external_payment,
    payment_payload,
)


def _invalid(field: str, message: str) -> ApiError:
    return ApiError(
        ErrorCode.CONTACT_UNLOCK_INVALID,
        ERROR_MESSAGES[ErrorCode.CONTACT_UNLOCK_INVALID],
        status_code=400,
        details={field: message},
    )


def contact_unlock_config_payload() -> dict[str, Any]:
    """返回匹配金页面配置；配置由管理员基础设置维护。"""

    return {
        "enabled": bool(get_setting_value("CONTACT_UNLOCK_ENABLED", True)),
        "amount_minor": int(get_setting_value("CONTACT_UNLOCK_AMOUNT_MINOR", 690)),
        "currency": "CNY",
        "title": str(get_setting_value("CONTACT_UNLOCK_TITLE", "")),
        "description": str(get_setting_value("CONTACT_UNLOCK_DESCRIPTION", "")),
        "note": str(get_setting_value("CONTACT_UNLOCK_NOTE", "")),
        "success_text": str(get_setting_value("CONTACT_UNLOCK_SUCCESS_TEXT", "")),
    }


def _provider_for_unlock(*, user: User, provider_public_id: str) -> User:
    try:
        provider_user = User.objects.get(
            public_id=provider_public_id,
            status=User.Status.ACTIVE,
            provider_enabled=True,
        )
    except (User.DoesNotExist, ValueError):
        raise _invalid("provider_public_id", "服务者不存在或不可解锁") from None
    if provider_user.id == user.id:
        raise _invalid("provider_public_id", "不能解锁自己的联系方式")
    return provider_user


def _contact_payload(provider_user: User, request: HttpRequest | None = None) -> dict[str, Any]:
    """仅在解锁成功后返回服务者加密联系方式的展示值。"""

    profile = getattr(provider_user, "provider_profile", None)
    if profile is None:
        raise _invalid("provider_public_id", "服务者尚未完善联系方式")
    wechat_id = decrypt_text(profile.wechat_id_encrypted) if profile.wechat_id_encrypted else ""
    wechat_media = (
        get_media_payloads([profile.wechat_qr_media_id], request)
        if profile.wechat_qr_media_id
        else []
    )
    if not wechat_id and not wechat_media:
        raise _invalid("contact", "服务者尚未填写微信联系方式")
    return {
        "wechat_id": wechat_id,
        "wechat_qr_media": wechat_media[0] if wechat_media else None,
    }


def _unlock_payload(
    unlock: ContactUnlock,
    request: HttpRequest | None = None,
    *,
    include_contact: bool = True,
) -> dict[str, Any]:
    """生成匹配金解锁响应。"""

    contact = (
        _contact_payload(unlock.provider_user, request=request)
        if include_contact and unlock.status == ContactUnlock.Status.UNLOCKED
        else None
    )
    return {
        "unlock_no": str(unlock.unlock_no),
        "provider_public_id": str(unlock.provider_user.public_id),
        "status": unlock.status,
        "amount_minor": unlock.amount_minor,
        "currency": "CNY",
        "platform_revenue_amount_minor": unlock.amount_minor,
        "payment": payment_payload(unlock.payment) if unlock.payment_id else None,
        "conversation_id": (str(unlock.conversation.public_id) if unlock.conversation_id else None),
        "contact": contact,
        "unlocked_at": unlock.unlocked_at,
        "created_at": unlock.created_at,
        "updated_at": unlock.updated_at,
    }


def get_unlock_config() -> dict[str, Any]:
    return contact_unlock_config_payload()


def create_contact_unlock(
    *,
    user: User,
    provider_public_id: str,
    payment_method: str = Payment.Method.BALANCE,
    idempotency_key: str | None = None,
    request: HttpRequest | None = None,
) -> dict[str, Any]:
    """创建平台信息匹配金支付并返回解锁状态。"""

    config = contact_unlock_config_payload()
    if not config["enabled"]:
        raise _invalid("contact_unlock", "信息匹配金功能未启用")
    provider_user = _provider_for_unlock(user=user, provider_public_id=provider_public_id)
    _contact_payload(provider_user, request=request)
    amount_minor = int(config["amount_minor"])
    if amount_minor <= 0:
        raise _invalid("amount_minor", "匹配金金额配置无效")
    normalized_key = (idempotency_key or f"auto:contact-unlock:{uuid.uuid4()}").strip()
    fingerprint = sensitive_fingerprint(
        {
            "user_id": user.id,
            "provider_user_id": provider_user.id,
            "amount_minor": amount_minor,
            "payment_method": payment_method,
        }
    )
    existing_unlocked = (
        ContactUnlock.objects.filter(
            user=user,
            provider_user=provider_user,
            status=ContactUnlock.Status.UNLOCKED,
        )
        .order_by("-updated_at", "-id")
        .first()
    )
    if existing_unlocked:
        return _unlock_payload(existing_unlocked, request=request)

    try:
        with transaction.atomic():
            existing = ContactUnlock.objects.filter(
                user=user,
                idempotency_key=normalized_key,
            ).first()
            if existing:
                if existing.request_fingerprint != fingerprint:
                    raise _invalid("idempotency_key", "匹配金幂等请求与原请求不一致")
                if existing.status == ContactUnlock.Status.UNLOCKED:
                    return _unlock_payload(existing, request=request)
                unlock = existing
            else:
                unlock = ContactUnlock.objects.create(
                    user=user,
                    provider_user=provider_user,
                    amount_minor=amount_minor,
                    idempotency_key=normalized_key,
                    request_fingerprint=fingerprint,
                )
            if payment_method == Payment.Method.BALANCE:
                payment_result = charge_wallet_for_order(
                    user=user,
                    order_no=str(unlock.unlock_no),
                    amount_minor=amount_minor,
                    idempotency_key=normalized_key,
                    business_type=Payment.BusinessType.CONTACT_UNLOCK,
                    business_no=str(unlock.unlock_no),
                )
            else:
                payment_result = create_external_payment(
                    user=user,
                    order_no=str(unlock.unlock_no),
                    amount_minor=amount_minor,
                    payment_method=payment_method,
                    description="见面聊平台信息匹配服务费",
                    idempotency_key=normalized_key,
                    business_type=Payment.BusinessType.CONTACT_UNLOCK,
                    business_no=str(unlock.unlock_no),
                )
            unlock.payment = payment_result.payment
            unlock.save(update_fields=["payment", "updated_at"])
            if payment_result.payment.status == Payment.Status.SUCCESS:
                confirm_contact_unlock_payment(payment=payment_result.payment)
                unlock.refresh_from_db()
            return {
                **_unlock_payload(unlock, request=request),
                "payment_action": (
                    "NONE"
                    if payment_result.payment.status == Payment.Status.SUCCESS
                    else "NATIVE_PAY"
                ),
                "reused": payment_result.reused,
            }
    except IntegrityError as exc:
        existing = ContactUnlock.objects.filter(
            user=user,
            idempotency_key=normalized_key,
        ).first()
        if existing and existing.request_fingerprint == fingerprint:
            return _unlock_payload(existing, request=request)
        raise _invalid("idempotency_key", "匹配金创建并发冲突，请使用相同请求重试") from exc


def confirm_contact_unlock_payment(*, payment: Payment) -> ContactUnlock:
    """支付成功后幂等解锁联系方式并创建长期联系会话。"""

    if payment.business_type != Payment.BusinessType.CONTACT_UNLOCK:
        raise _invalid("business_type", "支付单不是信息匹配金")
    with transaction.atomic():
        unlock = ContactUnlock.objects.select_for_update().filter(payment=payment).first()
        if unlock is None:
            unlock = (
                ContactUnlock.objects.select_for_update()
                .filter(
                    user_id=payment.user_id,
                    idempotency_key=payment.idempotency_key,
                )
                .first()
            )
        if unlock is None:
            raise _invalid("unlock_no", "匹配金解锁记录不存在")
        if unlock.status == ContactUnlock.Status.UNLOCKED:
            return unlock
        unlock.payment = payment
        unlock.status = ContactUnlock.Status.UNLOCKED
        unlock.unlocked_at = timezone.now()
        unlock.save(update_fields=["payment", "status", "unlocked_at", "updated_at"])
        ensure_contact_unlock_conversation(contact_unlock=unlock)
        profile = getattr(unlock.provider_user, "provider_profile", None)
        wechat_id = (
            decrypt_text(profile.wechat_id_encrypted)
            if profile and profile.wechat_id_encrypted
            else ""
        )
        ensure_contact_unlock_contact_message(
            contact_unlock=unlock,
            wechat_id=wechat_id,
            wechat_qr_media_id=(profile.wechat_qr_media_id if profile else None),
        )
    return unlock


def get_contact_unlock_status(
    *,
    user: User,
    provider_public_id: str,
) -> dict[str, Any]:
    """返回当前用户对指定服务者的沟通解锁状态，不返回联系方式。"""

    provider_user = _provider_for_unlock(user=user, provider_public_id=provider_public_id)
    unlock = (
        ContactUnlock.objects.select_related("conversation")
        .filter(
            user=user,
            provider_user=provider_user,
            status=ContactUnlock.Status.UNLOCKED,
        )
        .order_by("-updated_at", "-id")
        .first()
    )
    return {
        "provider_public_id": str(provider_user.public_id),
        "unlocked": unlock is not None,
        "unlock_no": str(unlock.unlock_no) if unlock else None,
        "conversation_id": (
            str(unlock.conversation.public_id) if unlock and unlock.conversation_id else None
        ),
        "unlocked_at": unlock.unlocked_at if unlock else None,
    }


def get_contact_unlock(
    *,
    user: User,
    unlock_no: str | uuid.UUID,
    request: HttpRequest | None = None,
) -> dict[str, Any]:
    """查询匹配金解锁状态；解锁成功后返回安全联系方式。"""

    try:
        unlock_uuid = uuid.UUID(str(unlock_no))
    except (TypeError, ValueError):
        raise _invalid("unlock_no", "解锁单号格式不正确") from None
    unlock = (
        ContactUnlock.objects.select_related("user", "provider_user", "payment", "conversation")
        .filter(unlock_no=unlock_uuid, user=user)
        .first()
    )
    if unlock is None:
        raise _invalid("unlock_no", "匹配金解锁记录不存在")
    return _unlock_payload(unlock, request=request)
