from __future__ import annotations

from rest_framework import serializers


class WalletResponseSerializer(serializers.Serializer):
    """用户钱包余额响应。"""

    currency = serializers.CharField(help_text="钱包币种")
    balance_amount_minor = serializers.IntegerField(help_text="钱包总余额，单位为分")
    frozen_amount_minor = serializers.IntegerField(help_text="冻结金额，单位为分")
    available_amount_minor = serializers.IntegerField(help_text="可用余额，单位为分")
    version = serializers.IntegerField(help_text="钱包版本号")
    updated_at = serializers.DateTimeField(help_text="钱包最近更新时间")


class WalletTransactionResponseSerializer(serializers.Serializer):
    """钱包流水响应。"""

    transaction_no = serializers.UUIDField(help_text="钱包流水 UUID")
    direction = serializers.CharField(help_text="资金方向，CREDIT 或 DEBIT")
    direction_text = serializers.CharField(help_text="资金方向中文含义")
    transaction_type = serializers.CharField(help_text="交易类型")
    transaction_type_text = serializers.CharField(help_text="交易类型中文含义")
    business_type = serializers.CharField(help_text="关联业务类型")
    business_no = serializers.CharField(help_text="关联业务单号")
    currency = serializers.CharField(help_text="币种")
    amount_minor = serializers.IntegerField(help_text="变动金额，单位为分")
    balance_after_amount_minor = serializers.IntegerField(help_text="变动后余额，单位为分")
    created_at = serializers.DateTimeField(help_text="流水创建时间")


class WalletTopUpRequestSerializer(serializers.Serializer):
    """管理员测试余额充值请求。"""

    target_user_public_id = serializers.UUIDField(help_text="获得测试余额的用户 UUID")
    currency = serializers.CharField(default="CNY", help_text="充值币种，当前仅支持 CNY")
    amount_minor = serializers.IntegerField(help_text="测试充值金额，单位为分")
    reason = serializers.CharField(help_text="测试充值原因，用于审计")


class WalletTopUpResponseSerializer(serializers.Serializer):
    """管理员测试余额充值响应。"""

    topup_no = serializers.UUIDField(help_text="测试充值单 UUID")
    status = serializers.CharField(help_text="测试充值状态")
    channel = serializers.CharField(help_text="测试充值渠道")
    currency = serializers.CharField(help_text="充值币种")
    amount_minor = serializers.IntegerField(help_text="充值金额，单位为分")
    wallet_balance_amount_minor = serializers.IntegerField(help_text="充值后钱包余额，单位为分")
    transaction_no = serializers.UUIDField(allow_null=True, help_text="钱包流水 UUID")


class WalletRechargeCreateRequestSerializer(serializers.Serializer):
    """用户生产余额充值请求。"""

    amount_minor = serializers.IntegerField(help_text="充值金额，单位为分，最低 1000 分")
    payment_method = serializers.ChoiceField(
        choices=["WECHAT_APP", "ALIPAY_APP"],
        help_text="充值支付方式，仅支持微信 App 或支付宝 App",
    )


class WalletRechargeResponseSerializer(serializers.Serializer):
    """生产余额充值响应。"""

    recharge_no = serializers.UUIDField(help_text="充值业务 UUID")
    user_public_id = serializers.UUIDField(help_text="获得余额的用户 UUID")
    source_type = serializers.CharField(help_text="充值来源")
    currency = serializers.CharField(help_text="充值币种")
    amount_minor = serializers.IntegerField(help_text="充值金额，单位为分")
    channel = serializers.CharField(help_text="支付渠道或人工充值渠道")
    status = serializers.CharField(help_text="充值状态")
    payment = serializers.DictField(allow_null=True, help_text="用户充值支付单摘要")
    withdrawable_at = serializers.DateTimeField(
        allow_null=True,
        help_text="余额可提现时间，充值成功后默认七天",
    )
    paid_at = serializers.DateTimeField(allow_null=True, help_text="支付成功时间")
    completed_at = serializers.DateTimeField(allow_null=True, help_text="入账完成时间")
    failed_at = serializers.DateTimeField(allow_null=True, help_text="失败时间")
    created_at = serializers.DateTimeField(help_text="充值创建时间")
    updated_at = serializers.DateTimeField(help_text="充值最近更新时间")


class AdminWalletRechargeRequestSerializer(serializers.Serializer):
    """管理员人工充值请求。"""

    target_user_public_id = serializers.UUIDField(help_text="获得余额的用户 UUID")
    amount_minor = serializers.IntegerField(help_text="充值金额，单位为分，最低 1000 分")
    reason = serializers.CharField(help_text="人工充值原因，用于审计")


class WalletRechargeListResponseSerializer(serializers.Serializer):
    """余额充值分页列表响应。"""

    items = WalletRechargeResponseSerializer(many=True, help_text="充值记录")
    total = serializers.IntegerField(help_text="充值记录总数")
    page = serializers.IntegerField(help_text="当前页码")
    page_size = serializers.IntegerField(help_text="每页数量")
