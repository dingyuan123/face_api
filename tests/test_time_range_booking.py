from __future__ import annotations

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from backend.catalog.models import ProviderService
from backend.common.exceptions import ApiError
from backend.locations.services import build_location_selection_token
from backend.messaging.models import Conversation, Message
from backend.orders.models import Order, OrderExtension
from backend.orders.services import (
    auto_refund_unstarted_orders,
    create_order,
    create_order_extension,
    expire_pending_accept_orders,
    pay_order,
    pay_order_extension,
    quote_order,
    quote_order_extension,
    transition_order,
)
from backend.providers.models import ProviderProfile
from backend.wallets.services import admin_top_up_wallet
from tests.test_booking_flow import (
    auth_headers,
    create_customer,
    create_provider_fixture,
    create_user,
)

pytestmark = pytest.mark.django_db


def test_time_range_booking_uses_start_time_and_duration() -> None:
    _provider, service, _ = create_provider_fixture("time-range-provider")
    customer = create_customer(
        "time-range-customer", create_user("time-range-admin", is_staff=True)
    )
    start_at = timezone.now() + timedelta(days=1)
    start_at = start_at.replace(minute=0, second=0, microsecond=0)

    quote = quote_order(
        user=customer,
        service_id=str(service.public_id),
        start_at=start_at,
        duration_minutes=120,
    )
    created = create_order(
        user=customer,
        service_id=str(service.public_id),
        start_at=start_at,
        duration_minutes=120,
        note="时间区间预约",
        expected_service_version=service.version,
        idempotency_key="time-range-order-1",
    )

    assert quote["booking_mode"] == "TIME_RANGE"
    assert quote["duration_minutes"] == 120
    assert quote["payable_amount_minor"] == service.price_amount_minor * 2
    assert created.order.scheduled_start_at == start_at
    assert created.order.scheduled_end_at == start_at + timedelta(minutes=120)
    assert created.order.schedule_slot is None


def test_time_range_booking_calculates_30_minute_service_price() -> None:
    """服务标准时长为 30 分钟时，预约 30 分钟按该服务时长价格计价。"""

    _provider, service, _ = create_provider_fixture("time-range-30-minute-provider")
    ProviderService.objects.filter(pk=service.pk).update(
        duration_minutes=30,
        price_amount_minor=6800,
    )
    service.refresh_from_db()
    customer = create_customer(
        "time-range-30-minute-customer",
        create_user("time-range-30-minute-admin", is_staff=True),
    )
    start_at = (timezone.now() + timedelta(days=1)).replace(
        minute=0,
        second=0,
        microsecond=0,
    )

    quote = quote_order(
        user=customer,
        service_id=str(service.public_id),
        start_at=start_at,
        duration_minutes=30,
    )
    created = create_order(
        user=customer,
        service_id=str(service.public_id),
        start_at=start_at,
        duration_minutes=30,
        note="30 分钟羽毛球陪练",
        expected_service_version=service.version,
        idempotency_key="time-range-30-minute-order-1",
    )

    assert quote["pricing_unit"] == "SERVICE_UNIT"
    assert quote["booking_unit_count"] == 1.0
    assert quote["duration_minutes"] == 30
    assert quote["original_amount_minor"] == 6800
    assert created.order.original_price_amount_minor == 6800
    assert created.order.duration_minutes == 30


def test_order_extension_extends_current_order_and_charges_delta() -> None:
    """履约中订单补时后延长结束时间，并按服务标准时长收取补时金额。"""

    _provider, service, _ = create_provider_fixture("order-extension-provider")
    ProviderService.objects.filter(pk=service.pk).update(
        duration_minutes=30,
        price_amount_minor=6800,
    )
    service.refresh_from_db()
    admin = create_user("order-extension-admin", is_staff=True)
    customer = create_customer("order-extension-customer", admin)
    admin_top_up_wallet(
        target_user=customer,
        created_by=admin,
        amount_minor=10000,
        reason="续单补时测试充值",
        idempotency_key="order-extension-topup-1",
    )
    start_at = (timezone.now() + timedelta(days=1)).replace(
        minute=0,
        second=0,
        microsecond=0,
    )
    created = create_order(
        user=customer,
        service_id=str(service.public_id),
        start_at=start_at,
        duration_minutes=30,
        note="续单测试",
        expected_service_version=service.version,
        idempotency_key="order-extension-base-1",
    )
    paid = pay_order(
        user=customer,
        order_no=str(created.order.order_no),
        expected_version=created.order.version,
    )
    accepted = transition_order(
        user=service.provider_user,
        order_no=str(created.order.order_no),
        expected_version=paid["order"]["version"],
        action="accept",
    )
    Order.objects.filter(pk=created.order.pk).update(
        scheduled_start_at=timezone.now() - timedelta(minutes=1),
        scheduled_end_at=timezone.now() + timedelta(minutes=29),
        start_window_deadline_at=timezone.now() + timedelta(minutes=9),
    )
    started = transition_order(
        user=service.provider_user,
        order_no=str(created.order.order_no),
        expected_version=accepted.version,
        action="start",
    )
    quote = quote_order_extension(
        user=customer,
        order_no=str(created.order.order_no),
        extend_duration_minutes=30,
        expected_order_version=started.version,
    )
    extension = create_order_extension(
        user=customer,
        order_no=str(created.order.order_no),
        extend_duration_minutes=30,
        expected_order_version=started.version,
        idempotency_key="order-extension-create-1",
    )
    paid_extension = pay_order_extension(
        user=customer,
        extension_no=extension["extension_no"],
        idempotency_key="order-extension-pay-1",
    )

    created.order.refresh_from_db()
    saved_extension = OrderExtension.objects.get(extension_no=extension["extension_no"])
    assert quote["amount_minor"] == service.price_amount_minor
    assert quote["new_end_at"] == quote["original_end_at"] + timedelta(minutes=30)
    assert extension["status"] == "PENDING_PAYMENT"
    assert paid_extension["status"] == "PAID"
    assert saved_extension.paid_at is not None
    assert created.order.duration_minutes == 60
    assert created.order.scheduled_end_at == quote["original_end_at"] + timedelta(minutes=30)
    assert created.order.extension_duration_minutes == 30
    assert created.order.extension_amount_minor == service.price_amount_minor
    assert created.order.paid_amount_minor == service.price_amount_minor * 2


def test_order_start_window_and_completion_duration_are_enforced() -> None:
    """开始履约受预约时间窗口限制，完成必须满足服务时长。"""

    _provider, service, _ = create_provider_fixture("order-time-window-provider")
    customer = create_customer(
        "order-time-window-customer",
        create_user("order-time-window-admin", is_staff=True),
    )
    start_at = (timezone.now() + timedelta(days=1)).replace(
        minute=0,
        second=0,
        microsecond=0,
    )
    created = create_order(
        user=customer,
        service_id=str(service.public_id),
        start_at=start_at,
        duration_minutes=60,
        note="时间窗口测试",
        expected_service_version=service.version,
        idempotency_key="order-time-window-1",
    )
    paid = pay_order(
        user=customer,
        order_no=str(created.order.order_no),
        expected_version=created.order.version,
    )
    accepted = transition_order(
        user=service.provider_user,
        order_no=str(created.order.order_no),
        expected_version=paid["order"]["version"],
        action="accept",
    )

    with pytest.raises(ApiError) as early:
        transition_order(
            user=service.provider_user,
            order_no=str(created.order.order_no),
            expected_version=accepted.version,
            action="start",
        )

    Order.objects.filter(pk=created.order.pk).update(
        scheduled_start_at=timezone.now() - timedelta(minutes=1),
        scheduled_end_at=timezone.now() + timedelta(minutes=59),
        start_window_deadline_at=timezone.now() + timedelta(minutes=9),
    )
    started = transition_order(
        user=service.provider_user,
        order_no=str(created.order.order_no),
        expected_version=accepted.version,
        action="start",
    )
    with pytest.raises(ApiError) as early_complete:
        transition_order(
            user=service.provider_user,
            order_no=str(created.order.order_no),
            expected_version=started.version,
            action="complete",
        )

    Order.objects.filter(pk=created.order.pk).update(
        started_at=timezone.now() - timedelta(minutes=61),
        scheduled_end_at=timezone.now() - timedelta(minutes=1),
    )
    completed = transition_order(
        user=service.provider_user,
        order_no=str(created.order.order_no),
        expected_version=started.version,
        action="complete",
    )

    assert early.value.details["start_at"] == "尚未到开始履约时间"
    assert early_complete.value.details["completed_at"] == "服务时长尚未满足，不能完成订单"
    assert completed.status == Order.Status.PENDING_CONFIRM


def test_unstarted_order_is_auto_refunded_after_start_window() -> None:
    """已接单但未开始履约的订单超过窗口后自动全额退款。"""

    _provider, service, _ = create_provider_fixture("order-auto-refund-provider")
    customer = create_customer(
        "order-auto-refund-customer",
        create_user("order-auto-refund-admin", is_staff=True),
    )
    start_at = (timezone.now() + timedelta(days=1)).replace(
        minute=0,
        second=0,
        microsecond=0,
    )
    created = create_order(
        user=customer,
        service_id=str(service.public_id),
        start_at=start_at,
        duration_minutes=60,
        note="自动退款测试",
        expected_service_version=service.version,
        idempotency_key="order-auto-refund-1",
    )
    paid = pay_order(
        user=customer,
        order_no=str(created.order.order_no),
        expected_version=created.order.version,
    )
    transition_order(
        user=service.provider_user,
        order_no=str(created.order.order_no),
        expected_version=paid["order"]["version"],
        action="accept",
    )
    Order.objects.filter(pk=created.order.pk).update(
        scheduled_start_at=timezone.now() - timedelta(minutes=20),
        start_window_deadline_at=None,
    )

    result = auto_refund_unstarted_orders()
    created.order.refresh_from_db()

    assert result == {"auto_refunded_count": 1}
    assert created.order.status == Order.Status.REFUNDED
    assert created.order.auto_refund_at is not None
    assert created.order.auto_refund_reason == "服务者未在预约时间窗口内开始履约"
    assert created.order.refunded_amount_minor == created.order.paid_amount_minor
    assert Message.objects.filter(
        conversation__order=created.order,
        message_type=Message.MessageType.SYSTEM,
        content="订单已因服务者未按时开始履约而自动退款，退款已原路处理。",
    ).exists()
    conversation = Conversation.objects.filter(order=created.order).first()
    assert conversation is not None
    assert conversation.status == Conversation.Status.CLOSED


def test_time_range_booking_rejects_overlapping_orders() -> None:
    _provider, service, _ = create_provider_fixture("time-range-overlap-provider")
    admin = create_user("time-range-overlap-admin", is_staff=True)
    first_customer = create_customer("time-range-first", admin)
    second_customer = create_customer("time-range-second", admin)
    start_at = (timezone.now() + timedelta(days=1)).replace(
        minute=0,
        second=0,
        microsecond=0,
    )

    create_order(
        user=first_customer,
        service_id=str(service.public_id),
        start_at=start_at,
        duration_minutes=120,
        note="第一条预约",
        expected_service_version=service.version,
        idempotency_key="time-range-overlap-1",
    )

    with pytest.raises(ApiError) as raised:
        create_order(
            user=second_customer,
            service_id=str(service.public_id),
            start_at=start_at + timedelta(hours=1),
            duration_minutes=60,
            note="重叠预约",
            expected_service_version=service.version,
            idempotency_key="time-range-overlap-2",
        )

    assert raised.value.machine_code == "ORDER_INVALID"


def test_time_range_booking_respects_accept_orders_toggle() -> None:
    provider, service, _ = create_provider_fixture("time-range-toggle-provider")
    customer = create_customer(
        "time-range-toggle-customer", create_user("time-range-toggle-admin", is_staff=True)
    )
    profile = ProviderProfile.objects.get(user=provider)
    profile.accept_orders = False
    profile.save(update_fields=["accept_orders", "updated_at"])
    start_at = (timezone.now() + timedelta(days=1)).replace(
        minute=0,
        second=0,
        microsecond=0,
    )

    with pytest.raises(ApiError) as raised:
        quote_order(
            user=customer,
            service_id=str(service.public_id),
            start_at=start_at,
            duration_minutes=60,
        )

    assert raised.value.machine_code == "PROVIDER_NOT_ACCEPTING_ORDERS"


def test_time_range_booking_api_does_not_require_slot_id() -> None:
    _provider, service, _ = create_provider_fixture("time-range-api-provider")
    customer = create_customer(
        "time-range-api-customer",
        create_user("time-range-api-admin", is_staff=True),
    )
    location_token, _ = build_location_selection_token(
        {
            "provider_poi_id": "time-range-poi",
            "name": "市民运动中心",
            "address": "公共运动路 88 号",
            "province": "四川省",
            "city": "泸州市",
            "district": "江阳区",
            "category_code": "PUBLIC_SPORTS",
            "category_name": "运动场馆",
            "latitude": 28.871,
            "longitude": 105.442,
            "coordinate_system": "GCJ02",
        }
    )
    start_at = (timezone.now() + timedelta(days=1)).replace(
        minute=0,
        second=0,
        microsecond=0,
    )
    response = APIClient().post(
        reverse("v1:orders"),
        {
            "service_id": str(service.public_id),
            "start_at": start_at.isoformat(),
            "duration_minutes": 60,
            "expected_service_version": service.version,
            "location_selection_token": location_token,
            "note": "API 时间区间预约",
        },
        format="json",
        **auth_headers(customer),
    )

    assert response.status_code == 201
    assert response.json()["data"]["schedule_slot"]["booking_mode"] == "TIME_RANGE"


def test_pending_accept_order_expires_and_hides_from_active_list() -> None:
    _provider, service, _ = create_provider_fixture("time-range-expire-provider")
    admin = create_user("time-range-expire-admin", is_staff=True)
    customer = create_customer("time-range-expire-customer", admin)
    start_at = (timezone.now() + timedelta(days=1)).replace(
        minute=0,
        second=0,
        microsecond=0,
    )
    created = create_order(
        user=customer,
        service_id=str(service.public_id),
        start_at=start_at,
        duration_minutes=60,
        note="超时订单",
        expected_service_version=service.version,
        idempotency_key="time-range-expire-1",
    )
    pay_order(
        user=customer,
        order_no=str(created.order.order_no),
        expected_version=created.order.version,
    )
    Order.objects.filter(pk=created.order.pk).update(
        accept_deadline_at=timezone.now() - timedelta(minutes=1)
    )

    result = expire_pending_accept_orders()

    created.order.refresh_from_db()
    assert result["expired_count"] == 1
    assert created.order.status == Order.Status.EXPIRED
