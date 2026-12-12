"""平台信息匹配金配置、创建和解锁响应文档模型。"""

from __future__ import annotations

from rest_framework import serializers

from backend.media.api.serializers import MediaAssetSummarySerializer
from backend.payments.api.serializers import PaymentDetailSerializer


class ContactUnlockConfigSerializer(serializers.Serializer):
    """匹配金页面配置。"""

    enabled = serializers.BooleanField(help_text="是否启用信息匹配金")
    amount_minor = serializers.IntegerField(help_text="平台信息匹配金，单位为分")
    currency = serializers.CharField(help_text="币种")
    title = serializers.CharField(help_text="匹配金页面标题")
    description = serializers.CharField(help_text="匹配金页面说明")
    note = serializers.CharField(help_text="不可退款备注")
    success_text = serializers.CharField(help_text="解锁成功提示")


class ContactUnlockContactSerializer(serializers.Serializer):
    """支付成功后返回的服务者联系方式。"""

    wechat_id = serializers.CharField(help_text="服务者微信号")
    wechat_qr_media = MediaAssetSummarySerializer(
        allow_null=True,
        help_text="服务者微信二维码媒体摘要",
    )


class ContactUnlockStatusSerializer(serializers.Serializer):
    """当前用户对服务者的沟通解锁状态。"""

    provider_public_id = serializers.UUIDField(help_text="服务者公开 UUID")
    unlocked = serializers.BooleanField(help_text="是否已解锁长期沟通")
    unlock_no = serializers.UUIDField(
        allow_null=True,
        help_text="已解锁的匹配金业务 UUID；未解锁时为空",
    )
    conversation_id = serializers.UUIDField(
        allow_null=True,
        help_text="可直接聊天的长期会话 UUID；未解锁时为空",
    )
    unlocked_at = serializers.DateTimeField(
        allow_null=True,
        help_text="解锁时间；未解锁时为空",
    )


class ContactUnlockCreateRequestSerializer(serializers.Serializer):
    """创建信息匹配金解锁请求。"""

    provider_public_id = serializers.UUIDField(help_text="服务者公开 UUID")
    payment_method = serializers.ChoiceField(
        choices=["BALANCE", "WECHAT_APP", "ALIPAY_APP"],
        default="BALANCE",
        help_text="匹配金支付方式",
    )


class ContactUnlockResponseSerializer(serializers.Serializer):
    """信息匹配金解锁响应。"""

    unlock_no = serializers.UUIDField(help_text="匹配金解锁业务 UUID")
    provider_public_id = serializers.UUIDField(help_text="服务者公开 UUID")
    status = serializers.ChoiceField(
        choices=["PENDING", "UNLOCKED", "CANCELED"],
        help_text="匹配金解锁状态",
    )
    amount_minor = serializers.IntegerField(help_text="匹配金金额，单位为分")
    currency = serializers.CharField(help_text="币种")
    platform_revenue_amount_minor = serializers.IntegerField(
        help_text="平台归属收入，单位为分",
    )
    payment = PaymentDetailSerializer(allow_null=True, help_text="匹配金支付单")
    conversation_id = serializers.UUIDField(
        allow_null=True,
        help_text="长期联系会话 UUID",
    )
    contact = ContactUnlockContactSerializer(
        allow_null=True,
        help_text="解锁成功后返回的服务者联系方式",
    )
    payment_action = serializers.CharField(
        required=False,
        help_text="NATIVE_PAY 表示需要调起原生支付",
    )
    reused = serializers.BooleanField(required=False, help_text="是否幂等重放")
    unlocked_at = serializers.DateTimeField(allow_null=True, help_text="解锁时间")
    created_at = serializers.DateTimeField(help_text="创建时间")
    updated_at = serializers.DateTimeField(help_text="更新时间")
