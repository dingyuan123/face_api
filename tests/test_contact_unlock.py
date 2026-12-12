from __future__ import annotations

import hashlib
import uuid
from decimal import Decimal

import pytest
from django.test import override_settings

from backend.common.crypto import encrypt_text
from backend.integrations.payments.contracts import PaymentNotification
from backend.media.models import MediaAsset
from backend.messaging.contact_unlock_services import (
    create_contact_unlock,
    get_contact_unlock,
    get_contact_unlock_status,
)
from backend.messaging.models import ContactUnlock, Message
from backend.messaging.services import get_or_create_provider_conversation
from backend.payments.models import Payment
from backend.payments.services import handle_payment_notification
from backend.wallets.services import admin_top_up_wallet
from tests.test_booking_flow import (
    create_customer,
    create_provider_fixture,
    create_user,
)

pytestmark = pytest.mark.django_db


@override_settings(
    CONTACT_UNLOCK_ENABLED=True,
    CONTACT_UNLOCK_AMOUNT_MINOR=690,
    PAYMENT_MODE="MOCK_BALANCE",
)
def test_contact_unlock_payment_creates_conversation_and_releases_contact() -> None:
    admin = create_user("contact-unlock-admin", is_staff=True)
    customer = create_customer("contact-unlock-customer", admin)
    provider, _service, _slot = create_provider_fixture("contact-unlock-provider")
    profile = provider.provider_profile
    qr_media_id = str(uuid.uuid4())
    qr_hash = uuid.uuid4().hex + uuid.uuid4().hex
    MediaAsset.objects.create(
        public_id=qr_media_id,
        owner=provider,
        purpose=MediaAsset.Purpose.CONTACT_QR,
        storage_key=f"contact-unlock/{provider.id}/{qr_media_id}",
        content_type="image/png",
        extension="png",
        byte_size=1024,
        width=800,
        height=800,
        sha256=qr_hash,
        request_fingerprint=hashlib.sha256(f"{qr_hash}:request".encode()).hexdigest(),
    )
    profile.wechat_id_encrypted = encrypt_text("wechat_contact_123")
    profile.wechat_qr_media_id = qr_media_id
    profile.save(update_fields=["wechat_id_encrypted", "wechat_qr_media_id", "updated_at"])
    admin_top_up_wallet(
        target_user=customer,
        created_by=admin,
        amount_minor=1000,
        reason="匹配金测试充值",
        idempotency_key="contact-unlock-topup-1",
    )

    first = create_contact_unlock(
        user=customer,
        provider_public_id=str(provider.public_id),
        idempotency_key="contact-unlock-1",
    )
    second = create_contact_unlock(
        user=customer,
        provider_public_id=str(provider.public_id),
        idempotency_key="contact-unlock-2",
    )
    detail = get_contact_unlock(user=customer, unlock_no=first["unlock_no"])
    detail_by_uuid = get_contact_unlock(
        user=customer,
        unlock_no=uuid.UUID(first["unlock_no"]),
    )
    status = get_contact_unlock_status(
        user=customer,
        provider_public_id=str(provider.public_id),
    )
    conversation = get_or_create_provider_conversation(
        user=customer,
        provider_public_id=str(provider.public_id),
    )

    assert first["status"] == "UNLOCKED"
    assert detail_by_uuid["unlock_no"] == first["unlock_no"]
    assert status["unlocked"] is True
    assert status["conversation_id"] == first["conversation_id"]
    assert conversation["conversation_id"] == first["conversation_id"]
    assert first["contact"]["wechat_id"] == "wechat_contact_123"
    assert first["conversation_id"]
    assert second["unlock_no"] == first["unlock_no"]
    assert detail["contact"]["wechat_id"] == "wechat_contact_123"
    assert ContactUnlock.objects.filter(user=customer, provider_user=provider).count() == 1
    assert first["platform_revenue_amount_minor"] == 690
    assert first["amount_minor"] == 690
    assert Decimal(first["amount_minor"]) == Decimal("690")
    messages = Message.objects.filter(
        conversation__public_id=first["conversation_id"],
        client_message_id=f"system:contact-unlock:{first['unlock_no']}",
    )
    assert messages.count() == 1
    contact_message = messages.get()
    assert contact_message.message_type == Message.MessageType.SYSTEM
    assert "wechat_contact_123" in contact_message.content
    assert str(contact_message.media.public_id) == qr_media_id


@override_settings(
    CONTACT_UNLOCK_ENABLED=True,
    CONTACT_UNLOCK_AMOUNT_MINOR=690,
    PAYMENT_GATEWAY_MODE="MOCK",
)
def test_contact_unlock_external_payment_callback_is_idempotent() -> None:
    admin = create_user("contact-unlock-callback-admin", is_staff=True)
    customer = create_customer("contact-unlock-callback-customer", admin)
    provider, _service, _slot = create_provider_fixture("contact-unlock-callback-provider")
    profile = provider.provider_profile
    profile.wechat_id_encrypted = encrypt_text("wechat_callback_123")
    profile.save(update_fields=["wechat_id_encrypted", "updated_at"])

    created = create_contact_unlock(
        user=customer,
        provider_public_id=str(provider.public_id),
        payment_method=Payment.Method.WECHAT_APP,
        idempotency_key="contact-unlock-callback-1",
    )
    payment = Payment.objects.get(payment_no=created["payment"]["payment_no"])
    notification = PaymentNotification(
        event_type="TRANSACTION.SUCCESS",
        out_trade_no=payment.payment_no.hex,
        transaction_no="wechat-contact-unlock-transaction-1",
        amount_minor=payment.amount_minor,
        success=True,
        channel_status="SUCCESS",
    )

    first = handle_payment_notification(notification=notification)
    repeated = handle_payment_notification(notification=notification)
    detail = get_contact_unlock(user=customer, unlock_no=created["unlock_no"])

    assert first.status == Payment.Status.SUCCESS
    assert repeated.status == Payment.Status.SUCCESS
    assert detail["status"] == "UNLOCKED"
    assert detail["contact"]["wechat_id"] == "wechat_callback_123"
    assert detail["conversation_id"]
