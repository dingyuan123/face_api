from __future__ import annotations

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from backend.common.exceptions import ApiError
from backend.locations.services import build_location_selection_token
from backend.orders.services import create_order, quote_order
from backend.providers.models import ProviderProfile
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
