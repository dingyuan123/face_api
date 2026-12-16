"""生产余额充值、管理员人工充值和七天提现锁服务。"""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

from django.conf import settings
from django.db import IntegrityError, transaction
from django.http import HttpRequest
from django.utils import timezone

from backend.accounts.models import User
from backend.common.crypto import sensitive_fingerprint
from backend.common.errors import ERROR_MESSAGES, ErrorCode
from backend.common.exceptions import ApiError
from backend.payments.models import Payment
from backend.payments.services import create_external_payment, payment_payload
from backend.wallets.models import WalletAccount, WalletRecharge, WalletTransaction
from backend.wallets.services import credit_wallet, get_or_create_wallet


def _invalid(field: str, message: str) -> ApiError:
    return ApiError(
        ErrorCode.WALLET_TRANSACTION_CONFLICT,
        ERROR_MESSAGES[ErrorCode.WALLET_TRANSACTION_CONFLICT],
        status_code=400,
        details={field: message},
    )


def _validate_recharge_amount(amount_minor: int) -> int:
    if not isinstance(amount_minor, int) or amount_minor <= 0:
        raise _invalid("amount_minor", "充值金额必须大于 0，单位为分")
    minimum = int(settings.WALLET_RECHARGE_MIN_AMOUNT_MINOR)
    maximum = int(settings.WALLET_RECHARGE_MAX_AMOUNT_MINOR)
    if amount_minor < minimum:
        raise _invalid("amount_minor", f"单笔充值不能低于 {minimum} 分")
    if maximum > 0 and amount_minor > maximum:
        raise _invalid("amount_minor", f"单笔充值不能超过 {maximum} 分")
    return amount_minor


def _normalize_idempotency_key(value: str | None, prefix: str) -> str:
    if value is None:
        return f"auto:{prefix}:{uuid.uuid4()}"
    key = value.strip()
    if not key or len(key) > 128:
        raise _invalid("idempotency_key", "幂等键长度必须在 1 到 128 之间")
    return key


def _withdrawable_at(paid_at) -> Any:
    return paid_at + timedelta(days=int(settings.WALLET_RECHARGE_WITHDRAW_LOCK_DAYS))


def wallet_recharge_payload(
    recharge: WalletRecharge,
    request: HttpRequest | None = None,
) -> dict[str, Any]:
    """返回余额充值安全摘要。"""

    return {
        "recharge_no": str(recharge.recharge_no),
        "user_public_id": str(recharge.user.public_id),
        "source_type": recharge.source_type,
        "currency": recharge.currency,
        "amount_minor": recharge.amount_minor,
        "channel": recharge.channel,
        "status": recharge.status,
        "payment": payment_payload(recharge.payment) if recharge.payment_id else None,
        "withdrawable_at": recharge.withdrawable_at,
        "paid_at": recharge.paid_at,
        "completed_at": recharge.completed_at,
        "failed_at": recharge.failed_at,
        "created_at": recharge.created_at,
        "updated_at": recharge.updated_at,
    }


def _credit_recharge(
    *,
    recharge: WalletRecharge,
    account: WalletAccount,
    transaction_type: str,
    business_type: str,
    idempotency_key: str,
) -> None:
    credit_wallet(
        user=recharge.user,
        amount_minor=recharge.amount_minor,
        transaction_type=transaction_type,
        business_type=business_type,
        business_no=str(recharge.recharge_no),
        idempotency_key=idempotency_key,
        request_fingerprint=recharge.request_fingerprint,
    )
    account.refresh_from_db()


def create_wallet_recharge(
    *,
    user: User,
    amount_minor: int,
    payment_method: str,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """创建用户生产余额充值并返回微信或支付宝支付参数。"""

    amount_minor = _validate_recharge_amount(amount_minor)
    if payment_method not in {Payment.Method.WECHAT_APP, Payment.Method.ALIPAY_APP}:
        raise _invalid("payment_method", "余额充值仅支持微信 App 或支付宝 App")
    normalized_key = _normalize_idempotency_key(idempotency_key, "wallet-recharge")
    fingerprint = sensitive_fingerprint(
        {
            "amount_minor": amount_minor,
            "payment_method": payment_method,
            "currency": "CNY",
        }
    )
    try:
        with transaction.atomic():
            existing = WalletRecharge.objects.filter(
                user=user,
                idempotency_key=normalized_key,
            ).first()
            if existing:
                if existing.request_fingerprint != fingerprint:
                    raise _invalid("idempotency_key", "充值幂等请求与原请求不一致")
                return {**wallet_recharge_payload(existing), "reused": True}
            recharge = WalletRecharge.objects.create(
                user=user,
                account=get_or_create_wallet(user),
                source_type=WalletRecharge.SourceType.USER_RECHARGE,
                amount_minor=amount_minor,
                channel=payment_method,
                status=WalletRecharge.Status.PENDING_PAYMENT,
                idempotency_key=normalized_key,
                request_fingerprint=fingerprint,
            )
            payment_result = create_external_payment(
                user=user,
                order_no=str(recharge.recharge_no),
                amount_minor=amount_minor,
                payment_method=payment_method,
                description="见面聊余额充值",
                idempotency_key=normalized_key,
                business_type=Payment.BusinessType.WALLET_RECHARGE,
                business_no=str(recharge.recharge_no),
            )
            recharge.payment = payment_result.payment
            recharge.save(update_fields=["payment", "updated_at"])
            return {
                **wallet_recharge_payload(recharge),
                "payment_action": (
                    "NONE"
                    if payment_result.payment.status == Payment.Status.SUCCESS
                    else "NATIVE_PAY"
                ),
                "reused": payment_result.reused,
            }
    except IntegrityError as exc:
        existing = WalletRecharge.objects.filter(
            user=user,
            idempotency_key=normalized_key,
        ).first()
        if existing and existing.request_fingerprint == fingerprint:
            return {**wallet_recharge_payload(existing), "reused": True}
        raise _invalid("idempotency_key", "充值请求并发冲突，请使用相同请求重试") from exc


def confirm_wallet_recharge_payment(*, payment: Payment) -> WalletRecharge:
    """支付成功后幂等入账余额，并设置七天提现锁。"""

    if payment.business_type != Payment.BusinessType.WALLET_RECHARGE:
        raise _invalid("business_type", "支付单不是余额充值")
    with transaction.atomic():
        recharge = (
            WalletRecharge.objects.select_for_update()
            .select_related("user", "account", "payment")
            .filter(payment=payment)
            .first()
        )
        if recharge is None:
            recharge = (
                WalletRecharge.objects.select_for_update()
                .select_related("user", "account", "payment")
                .filter(recharge_no=payment.business_no)
                .first()
            )
        if recharge is None:
            raise _invalid("recharge_no", "余额充值记录不存在")
        if recharge.status == WalletRecharge.Status.SUCCESS:
            return recharge
        if recharge.status != WalletRecharge.Status.PENDING_PAYMENT:
            raise _invalid("status", "当前充值状态不允许入账")
        now = timezone.now()
        recharge.payment = payment
        recharge.status = WalletRecharge.Status.SUCCESS
        recharge.paid_at = payment.paid_at or now
        recharge.completed_at = now
        recharge.withdrawable_at = _withdrawable_at(recharge.paid_at)
        recharge.save(
            update_fields=[
                "payment",
                "status",
                "paid_at",
                "completed_at",
                "withdrawable_at",
                "updated_at",
            ]
        )
        _credit_recharge(
            recharge=recharge,
            account=recharge.account,
            transaction_type=WalletTransaction.TransactionType.WALLET_RECHARGE,
            business_type="WALLET_RECHARGE",
            idempotency_key=f"wallet-recharge:{recharge.recharge_no}",
        )
        return recharge


def admin_create_wallet_recharge(
    *,
    target_user: User,
    created_by: User,
    amount_minor: int,
    reason: str,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """管理员人工充值生产余额，保留原因和操作审计。"""

    amount_minor = _validate_recharge_amount(amount_minor)
    normalized_key = _normalize_idempotency_key(idempotency_key, "admin-wallet-recharge")
    fingerprint = sensitive_fingerprint(
        {
            "target_user_id": target_user.id,
            "amount_minor": amount_minor,
            "reason": reason.strip(),
        }
    )
    try:
        with transaction.atomic():
            existing = WalletRecharge.objects.filter(
                user=target_user,
                idempotency_key=normalized_key,
            ).first()
            if existing:
                if existing.request_fingerprint != fingerprint:
                    raise _invalid("idempotency_key", "充值幂等请求与原请求不一致")
                return wallet_recharge_payload(existing)
            now = timezone.now()
            recharge = WalletRecharge.objects.create(
                user=target_user,
                account=get_or_create_wallet(target_user),
                source_type=WalletRecharge.SourceType.ADMIN_MANUAL,
                amount_minor=amount_minor,
                channel="ADMIN_MANUAL",
                status=WalletRecharge.Status.SUCCESS,
                idempotency_key=normalized_key,
                request_fingerprint=fingerprint,
                created_by_user_id=created_by.id,
                reason=reason.strip(),
                paid_at=now,
                completed_at=now,
                withdrawable_at=_withdrawable_at(now),
            )
            _credit_recharge(
                recharge=recharge,
                account=recharge.account,
                transaction_type=WalletTransaction.TransactionType.WALLET_RECHARGE,
                business_type="ADMIN_WALLET_RECHARGE",
                idempotency_key=normalized_key,
            )
            return wallet_recharge_payload(recharge)
    except IntegrityError as exc:
        existing = WalletRecharge.objects.filter(
            user=target_user,
            idempotency_key=normalized_key,
        ).first()
        if existing and existing.request_fingerprint == fingerprint:
            return wallet_recharge_payload(existing)
        raise _invalid("idempotency_key", "充值请求并发冲突，请使用相同请求重试") from exc


def get_wallet_recharge(*, user: User, recharge_no: str) -> dict[str, Any]:
    try:
        recharge_uuid = uuid.UUID(str(recharge_no))
    except ValueError:
        raise _invalid("recharge_no", "充值单号格式不正确") from None
    recharge = (
        WalletRecharge.objects.select_related("user", "payment")
        .filter(
            recharge_no=recharge_uuid,
            user=user,
        )
        .first()
    )
    if recharge is None:
        raise _invalid("recharge_no", "充值记录不存在")
    return wallet_recharge_payload(recharge)


def list_wallet_recharges(*, user: User, page: int = 1, page_size: int = 20) -> dict[str, Any]:
    queryset = (
        WalletRecharge.objects.select_related("payment")
        .filter(user=user)
        .order_by("-created_at", "-id")
    )
    total = queryset.count()
    start = max(0, (page - 1) * page_size)
    return {
        "items": [wallet_recharge_payload(item) for item in queryset[start : start + page_size]],
        "total": total,
        "page": page,
        "page_size": page_size,
    }
