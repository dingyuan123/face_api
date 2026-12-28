from __future__ import annotations

import re
import uuid
from typing import ClassVar
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import models, transaction
from django.utils import timezone


class OrderNumberSequence(models.Model):
    """订单编号每日流水号计数表，数据库序列保证并发下单不重复。"""

    id = models.BigAutoField(primary_key=True, db_comment="订单编号流水自增主键")
    date_key = models.CharField(
        max_length=8,
        unique=True,
        db_comment="订单编号日期键，按业务时区 YYYYMMDD 保存",
    )
    last_value = models.PositiveIntegerField(
        default=0,
        db_comment="当日已分配的订单流水号，范围 1 到 999999",
    )
    updated_at = models.DateTimeField(auto_now=True, db_comment="流水号最近分配时间")

    class Meta:
        db_table = "order_number_sequences"
        db_table_comment = "订单编号每日流水号计数表"


def _order_no_check_digits(body: str) -> str:
    """使用 ISO 7064 MOD 97-10 计算两位订单编号校验位。"""

    remainder = 0
    for char in body:
        remainder = (remainder * 36 + int(char, 36)) % 97
    return f"{(97 - remainder) % 97:02d}"


def generate_order_no() -> str:
    """生成不含连字符的可读订单编号：前缀 + 日期 + 六位流水 + 两位校验位。"""

    prefix = str(getattr(settings, "ORDER_NO_PREFIX", "JML")).strip().upper()
    if not re.fullmatch(r"[A-Z0-9]{1,8}", prefix):
        raise ImproperlyConfigured("ORDER_NO_PREFIX 只能包含 1 到 8 位大写字母或数字。")
    date_key = timezone.now().astimezone(ZoneInfo(settings.API_DISPLAY_TIMEZONE)).strftime("%Y%m%d")
    with transaction.atomic():
        sequence, _ = OrderNumberSequence.objects.get_or_create(date_key=date_key)
        sequence = OrderNumberSequence.objects.select_for_update().get(pk=sequence.pk)
        if sequence.last_value >= 999_999:
            raise RuntimeError("当日订单编号流水号已耗尽")
        sequence.last_value += 1
        sequence.save(update_fields=["last_value", "updated_at"])
        serial = sequence.last_value
    body = f"{prefix}{date_key}{serial:06d}"
    return f"{body}{_order_no_check_digits(body)}"


class Order(models.Model):
    """用户预约订单主表。"""

    class Status(models.TextChoices):
        PENDING_PAYMENT = "PENDING_PAYMENT", "待支付"
        PENDING_ACCEPT = "PENDING_ACCEPT", "待接单"
        PENDING_SERVICE = "PENDING_SERVICE", "待履约"
        IN_SERVICE = "IN_SERVICE", "履约中"
        PENDING_CONFIRM = "PENDING_CONFIRM", "待确认"
        COMPLETED = "COMPLETED", "已完成"
        CANCELED = "CANCELED", "已取消"
        REFUNDED = "REFUNDED", "已退款"
        EXPIRED = "EXPIRED", "已过期"

    id = models.BigAutoField(primary_key=True, db_comment="订单自增主键")
    order_no = models.CharField(
        max_length=64,
        unique=True,
        editable=False,
        default=generate_order_no,
        db_comment="对外订单业务编号，格式为前缀+YYYYMMDD+六位流水+两位校验位；旧记录保留原 UUID",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="orders",
        db_comment="下单用户",
    )
    provider_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="provider_orders",
        db_comment="服务者用户",
    )
    service = models.ForeignKey(
        "catalog.ProviderService",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="orders",
        db_comment="订单服务引用；服务删除后保留价格和服务快照",
    )
    schedule_slot = models.ForeignKey(
        "scheduling.ScheduleSlot",
        on_delete=models.PROTECT,
        related_name="orders",
        null=True,
        blank=True,
        db_comment="旧版预约时段引用；新版按时间区间预约时为空",
    )
    scheduled_start_at = models.DateTimeField(
        null=True,
        blank=True,
        db_comment="新版预约开始时间；与旧版 schedule_slot 二选一",
    )
    scheduled_end_at = models.DateTimeField(
        null=True,
        blank=True,
        db_comment="新版预约结束时间；由开始时间和时长计算",
    )
    duration_minutes = models.PositiveIntegerField(
        null=True,
        blank=True,
        db_comment="新版预约时长，单位分钟",
    )
    service_snapshot = models.JSONField(default=dict, db_comment="下单时服务价格和资料快照")
    provider_snapshot = models.JSONField(default=dict, db_comment="下单时服务者资料快照")
    slot_snapshot = models.JSONField(default=dict, db_comment="下单时预约时间快照")
    currency = models.CharField(max_length=3, default="CNY", db_comment="订单币种")
    original_price_amount_minor = models.BigIntegerField(db_comment="服务原价，单位为分")
    discount_amount_minor = models.BigIntegerField(default=0, db_comment="订单折扣金额，单位为分")
    platform_fee_amount_minor = models.BigIntegerField(default=0, db_comment="平台服务费，单位为分")
    platform_commission_amount_minor = models.BigIntegerField(
        default=0,
        db_comment="平台从服务者收入中抽取的佣金，单位为分；不增加用户应付金额",
    )
    payable_amount_minor = models.BigIntegerField(db_comment="订单应付金额，单位为分")
    paid_amount_minor = models.BigIntegerField(default=0, db_comment="订单已支付金额，单位为分")
    refunded_amount_minor = models.BigIntegerField(default=0, db_comment="订单已退款金额，单位为分")
    status = models.CharField(
        max_length=32,
        choices=Status.choices,
        default=Status.PENDING_PAYMENT,
        db_comment="订单状态",
    )
    note = models.CharField(max_length=500, blank=True, default="", db_comment="用户预约备注")
    meeting_location_poi_id = models.CharField(
        max_length=255,
        blank=True,
        default="",
        db_comment="订单见面地点地图 POI 标识；手动地址阶段保留为空",
    )
    meeting_location_name = models.CharField(
        max_length=200,
        blank=True,
        default="",
        db_comment="订单见面地点名称，供双方履约展示",
    )
    meeting_location_address = models.CharField(
        max_length=500,
        blank=True,
        default="",
        db_comment="订单见面地点完整地址，按订单参与人权限展示",
    )
    meeting_location_province = models.CharField(
        max_length=100,
        blank=True,
        default="",
        db_comment="见面地点省份名称",
    )
    meeting_location_city = models.CharField(
        max_length=100,
        blank=True,
        default="",
        db_comment="见面地点城市名称",
    )
    meeting_location_district = models.CharField(
        max_length=100,
        blank=True,
        default="",
        db_comment="见面地点区县名称",
    )
    meeting_location_latitude = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        null=True,
        blank=True,
        db_comment="见面地点纬度，按订单参与人权限展示",
    )
    meeting_location_longitude = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        null=True,
        blank=True,
        db_comment="见面地点经度，按订单参与人权限展示",
    )
    meeting_location_category_code = models.CharField(
        max_length=100,
        blank=True,
        default="",
        db_comment="见面地点地图分类代码，保留地点规则快照",
    )
    meeting_location_source = models.CharField(
        max_length=32,
        blank=True,
        default="",
        db_comment="见面地点来源，例如 TENCENT_MAP 或后续 MANUAL",
    )
    meeting_location_policy_version = models.CharField(
        max_length=64,
        blank=True,
        default="",
        db_comment="下单时地点过滤规则版本，避免历史订单被新规则重算",
    )
    meeting_location_selected_at = models.DateTimeField(
        null=True,
        blank=True,
        db_comment="用户确认见面地点的时间",
    )
    reject_reason = models.CharField(
        max_length=500, blank=True, default="", db_comment="服务者拒绝原因"
    )
    version = models.PositiveIntegerField(default=1, db_comment="订单乐观锁版本号")
    idempotency_key = models.CharField(
        max_length=128, null=True, blank=True, db_comment="下单请求幂等键"
    )
    request_fingerprint = models.CharField(max_length=64, db_comment="下单请求一致性摘要")
    created_at = models.DateTimeField(auto_now_add=True, db_comment="订单创建时间")
    updated_at = models.DateTimeField(auto_now=True, db_comment="订单最近更新时间")
    paid_at = models.DateTimeField(null=True, blank=True, db_comment="订单支付成功时间")
    completed_at = models.DateTimeField(null=True, blank=True, db_comment="订单完成时间")
    review_expires_at = models.DateTimeField(
        null=True,
        blank=True,
        db_comment="用户评价截止时间，订单完成后 7 天",
    )
    accept_deadline_at = models.DateTimeField(
        null=True,
        blank=True,
        db_comment="服务者接单截止时间；超过后订单自动过期",
    )
    started_at = models.DateTimeField(
        null=True,
        blank=True,
        db_comment="服务者实际开始履约时间；未开始时为空",
    )
    start_window_deadline_at = models.DateTimeField(
        null=True,
        blank=True,
        db_comment="允许开始履约的最后时间；超过后未开始自动退款",
    )
    auto_refund_at = models.DateTimeField(
        null=True,
        blank=True,
        db_comment="系统自动退款时间；非自动退款为空",
    )
    auto_refund_reason = models.CharField(
        max_length=200,
        blank=True,
        default="",
        db_comment="系统自动退款原因",
    )
    extension_duration_minutes = models.PositiveIntegerField(
        default=0,
        db_comment="已支付的续单补时累计分钟数",
    )
    extension_amount_minor = models.BigIntegerField(
        default=0,
        db_comment="已支付的续单补时累计金额，单位为分",
    )

    class Meta:
        db_table = "orders"
        db_table_comment = "用户预约订单主表"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=["user", "idempotency_key"],
                name="uniq_order_user_idempotency",
            ),
            models.UniqueConstraint(
                fields=["schedule_slot"],
                condition=~models.Q(
                    status__in=[
                        "CANCELED",
                        "REFUNDED",
                    ]
                ),
                name="uniq_order_active_schedule_slot",
            ),
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["user", "status", "created_at"]),
            models.Index(fields=["provider_user", "status", "created_at"]),
            models.Index(
                fields=["provider_user", "status", "scheduled_start_at", "scheduled_end_at"],
                name="idx_order_provider_time_range",
            ),
        ]


class OrderExtension(models.Model):
    """当前订单延长服务时间的补时申请和支付记录。"""

    class Status(models.TextChoices):
        PENDING_ACCEPT = "PENDING_ACCEPT", "待服务者确认"
        PENDING_PAYMENT = "PENDING_PAYMENT", "待支付"
        PAID = "PAID", "已支付并生效"
        CANCELED = "CANCELED", "已取消"
        REJECTED = "REJECTED", "服务者已拒绝"
        REFUNDED = "REFUNDED", "已退款"

    id = models.BigAutoField(primary_key=True, db_comment="订单补时自增主键")
    extension_no = models.UUIDField(
        default=uuid.uuid4,
        unique=True,
        editable=False,
        db_comment="对外补时业务 UUID",
    )
    order = models.ForeignKey(
        Order,
        on_delete=models.PROTECT,
        related_name="extensions",
        db_comment="被延长的预约订单",
    )
    requested_duration_minutes = models.PositiveIntegerField(
        db_comment="本次请求延长的分钟数",
    )
    start_at = models.DateTimeField(db_comment="补时开始时间，等于原订单结束时间")
    end_at = models.DateTimeField(db_comment="补时完成后的订单新结束时间")
    amount_minor = models.BigIntegerField(db_comment="本次补时应收金额，单位为分")
    platform_commission_amount_minor = models.BigIntegerField(
        default=0,
        db_comment="本次补时对应的平台佣金快照，单位为分",
    )
    status = models.CharField(
        max_length=32,
        choices=Status.choices,
        default=Status.PENDING_ACCEPT,
        db_comment="补时申请状态",
    )
    payment = models.ForeignKey(
        "payments.Payment",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="order_extensions",
        db_comment="补时支付单",
    )
    idempotency_key = models.CharField(
        max_length=128,
        null=True,
        blank=True,
        db_comment="补时创建请求幂等键，按订单隔离",
    )
    request_fingerprint = models.CharField(
        max_length=64,
        db_comment="补时请求一致性摘要",
    )
    accepted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="accepted_order_extensions",
        db_comment="确认补时的服务者用户",
    )
    accepted_at = models.DateTimeField(null=True, blank=True, db_comment="服务者确认时间")
    paid_at = models.DateTimeField(null=True, blank=True, db_comment="补时支付成功时间")
    canceled_at = models.DateTimeField(null=True, blank=True, db_comment="补时取消时间")
    reject_reason = models.CharField(
        max_length=500,
        blank=True,
        default="",
        db_comment="服务者拒绝补时原因",
    )
    version = models.PositiveIntegerField(default=1, db_comment="补时记录乐观锁版本号")
    created_at = models.DateTimeField(auto_now_add=True, db_comment="补时申请创建时间")
    updated_at = models.DateTimeField(auto_now=True, db_comment="补时申请最近更新时间")

    class Meta:
        db_table = "order_extensions"
        db_table_comment = "预约订单续单补时申请和支付记录表"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=["order", "idempotency_key"],
                name="uniq_order_extension_order_idempotency",
            ),
            models.CheckConstraint(
                condition=models.Q(requested_duration_minutes__gt=0),
                name="check_order_extension_duration_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(amount_minor__gt=0),
                name="check_order_extension_amount_positive",
            ),
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["order", "status", "created_at"]),
            models.Index(fields=["status", "created_at"]),
        ]

    def __str__(self) -> str:
        return f"OrderExtension({self.extension_no})"


class OrderScheduleSlot(models.Model):
    """订单实际锁定的连续小时时段关联表。"""

    id = models.BigAutoField(primary_key=True, db_comment="订单时段关联自增主键")
    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        related_name="order_schedule_slots",
        db_comment="预约订单",
    )
    schedule_slot = models.ForeignKey(
        "scheduling.ScheduleSlot",
        on_delete=models.PROTECT,
        related_name="order_schedule_slots",
        db_comment="订单锁定的预约小时单元",
    )
    position = models.PositiveSmallIntegerField(db_comment="连续小时单元顺序，0 表示预约开始时段")
    created_at = models.DateTimeField(
        auto_now_add=True,
        db_comment="订单时段关联创建时间",
    )

    class Meta:
        db_table = "order_schedule_slots"
        db_table_comment = "订单与连续预约小时单元关联表"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=["order", "schedule_slot"],
                name="uniq_order_schedule_slot",
            ),
            models.UniqueConstraint(
                fields=["order", "position"],
                name="uniq_order_schedule_slot_position",
            ),
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["schedule_slot", "order"]),
        ]


class OrderRefundRequest(models.Model):
    """用户退款申请和后台审核结果。"""

    class Status(models.TextChoices):
        PENDING = "PENDING", "待审核"
        REJECTED = "REJECTED", "审核拒绝"
        PROCESSING = "PROCESSING", "退款处理中"
        REFUNDED = "REFUNDED", "已退款"
        EXPIRED = "EXPIRED", "已过期"
        FAILED = "FAILED", "退款失败"
        CANCELED = "CANCELED", "用户撤销"

    id = models.BigAutoField(primary_key=True, db_comment="退款申请自增主键")
    request_no = models.UUIDField(
        default=uuid.uuid4,
        unique=True,
        editable=False,
        db_comment="对外退款申请业务 UUID",
    )
    order = models.ForeignKey(
        Order,
        on_delete=models.PROTECT,
        related_name="refund_requests",
        db_comment="申请退款的订单",
    )
    payment = models.ForeignKey(
        "payments.Payment",
        on_delete=models.PROTECT,
        related_name="order_refund_requests",
        db_comment="申请退款的已成功支付单",
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="submitted_refund_requests",
        db_comment="提交退款申请的用户",
    )
    reason = models.CharField(max_length=500, db_comment="用户退款申请原因")
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.PENDING,
        db_comment="退款申请状态：待审核、拒绝、处理中、已退款、失败或用户撤销",
    )
    currency = models.CharField(max_length=3, default="CNY", db_comment="退款币种")
    refund_amount_minor = models.PositiveBigIntegerField(
        db_comment="申请退款金额，单位为币种最小单位，CNY 为分"
    )
    approved_refund_amount_minor = models.PositiveBigIntegerField(
        null=True,
        blank=True,
        db_comment="管理员同意的实际退款金额，单位为分；为空表示尚未审核",
    )
    reviewed_by_user_id = models.BigIntegerField(
        null=True,
        blank=True,
        db_comment="执行后台审核的管理员用户主键",
    )
    review_note = models.CharField(
        max_length=500,
        blank=True,
        default="",
        db_comment="后台同意或拒绝说明",
    )
    reviewed_at = models.DateTimeField(
        null=True,
        blank=True,
        db_comment="后台审核完成时间",
    )
    payment_refund = models.ForeignKey(
        "payments.Refund",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="order_refund_requests",
        db_comment="退款成功后的支付退款记录",
    )
    failure_reason = models.CharField(
        max_length=500,
        blank=True,
        default="",
        db_comment="退款执行失败原因",
    )
    version = models.PositiveIntegerField(default=1, db_comment="退款申请乐观锁版本号")
    idempotency_key = models.CharField(
        max_length=128,
        null=True,
        blank=True,
        db_comment="退款申请幂等键，按用户隔离重复提交",
    )
    request_fingerprint = models.CharField(
        max_length=64,
        db_comment="退款申请订单、原因和版本一致性摘要",
    )
    created_at = models.DateTimeField(auto_now_add=True, db_comment="退款申请创建时间")
    updated_at = models.DateTimeField(auto_now=True, db_comment="退款申请最近更新时间")

    class Meta:
        db_table = "order_refund_requests"
        db_table_comment = "用户订单退款申请和后台审核表"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=["requested_by", "idempotency_key"],
                name="uniq_order_refund_request_user_idempotency",
            ),
            models.UniqueConstraint(
                fields=["order"],
                condition=models.Q(status__in=["PENDING", "PROCESSING"]),
                name="uniq_order_refund_request_active",
            ),
            models.CheckConstraint(
                condition=models.Q(refund_amount_minor__gt=0),
                name="check_order_refund_request_amount_positive",
            ),
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["status", "created_at"]),
            models.Index(fields=["order", "status", "created_at"]),
        ]


class OrderStatusLog(models.Model):
    """订单状态变更追加事件。"""

    class EventType(models.TextChoices):
        CREATED = "CREATED", "创建"
        PAID = "PAID", "支付"
        ACCEPTED = "ACCEPTED", "接单"
        REJECTED = "REJECTED", "拒绝"
        STARTED = "STARTED", "开始履约"
        COMPLETED_BY_PROVIDER = "COMPLETED_BY_PROVIDER", "服务者完成"
        CONFIRMED = "CONFIRMED", "用户确认完成"
        CANCELED = "CANCELED", "取消"
        REFUNDED = "REFUNDED", "退款"
        AUTO_REFUNDED = "AUTO_REFUNDED", "系统自动退款"
        EXPIRED = "EXPIRED", "过期"

    id = models.BigAutoField(primary_key=True, db_comment="订单事件自增主键")
    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        related_name="status_logs",
        db_comment="事件所属订单",
    )
    event_type = models.CharField(
        max_length=32,
        choices=EventType.choices,
        db_comment="订单事件类型",
    )
    from_status = models.CharField(
        max_length=32, blank=True, default="", db_comment="事件前订单状态"
    )
    to_status = models.CharField(max_length=32, db_comment="事件后订单状态")
    actor_user_id = models.BigIntegerField(null=True, blank=True, db_comment="执行事件的用户主键")
    reason = models.CharField(max_length=500, blank=True, default="", db_comment="事件原因")
    trace_id = models.CharField(
        max_length=64, blank=True, default="", db_comment="事件请求追踪标识"
    )
    created_at = models.DateTimeField(auto_now_add=True, db_comment="订单事件创建时间")

    class Meta:
        db_table = "order_status_logs"
        db_table_comment = "订单状态变更事件表"
        ordering: ClassVar[list[str]] = ["created_at", "id"]
