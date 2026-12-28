"""OpenAPI 文档按调用端和业务模块自动分组。"""

from __future__ import annotations

from typing import Any

ADMIN_TAG_RULES: tuple[tuple[str, str], ...] = (
    ("/admin/v1/audit-logs", "角色与审计"),
    ("/admin/v1/permissions", "角色与审计"),
    ("/admin/v1/roles", "角色与审计"),
    ("/admin/v1/auth", "登录与安全"),
    ("/admin/v1/dashboard", "数据看板"),
    ("/admin/v1/analytics", "数据看板"),
    ("/admin/v1/users", "用户管理"),
    ("/admin/v1/providers", "服务者与服务"),
    ("/api/v1/admin/provider-applications", "服务者与服务"),
    ("/api/v1/admin/provider-services", "服务者与服务"),
    ("/admin/v1/orders", "订单与售后"),
    ("/api/v1/admin/refund-requests", "订单与售后"),
    ("/admin/v1/coupons", "优惠券"),
    ("/admin/v1/membership", "会员"),
    ("/admin/v1/commission", "财务与提现"),
    ("/admin/v1/finance", "财务与提现"),
    ("/admin/v1/withdrawals", "财务与提现"),
    ("/api/v1/admin/withdrawals", "财务与提现"),
    ("/api/v1/admin/wallet", "财务与提现"),
    ("/admin/v1/reports", "内容与举报"),
    ("/api/v1/admin/moments", "内容与举报"),
    ("/admin/v1/sensitive-words", "内容与举报"),
    ("/api/v1/admin/news", "资讯管理"),
    ("/api/v1/admin/referral-policies", "推广奖励"),
    ("/api/v1/admin/referrals", "推广奖励"),
    ("/api/v1/admin/identity", "实名与入驻"),
    ("/admin/v1/settings", "系统设置"),
    ("/admin/v1/app-releases", "安装包发布"),
    ("/api/v1/admin/location-search", "地址搜索配置"),
    ("/api/v1/admin/search", "搜索配置"),
    ("/admin/v1/support", "客服工单"),
)

APP_TAG_RULES: tuple[tuple[str, str], ...] = (
    ("/api/v1/users/me/password", "账号与安全"),
    ("/api/v1/users/me/phone-binding", "账号与安全"),
    ("/api/v1/users/me/phone-change", "账号与安全"),
    ("/api/v1/users/me/security", "账号与安全"),
    ("/api/v1/users/me/share-poster", "分享推广"),
    ("/api/v1/users/me", "个人中心"),
    ("/api/v1/users", "动态与社交"),
    ("/api/v1/auth", "账号与安全"),
    ("/api/v1/account", "账号与安全"),
    ("/api/v1/me/security", "账号与安全"),
    ("/api/v1/me", "个人中心"),
    ("/api/v1/", "平台概览"),
    ("/api/v1/home", "首页与搜索"),
    ("/api/v1/search", "首页与搜索"),
    ("/api/v1/profile-options", "首页与搜索"),
    ("/api/v1/moment-options", "首页与搜索"),
    ("/api/v1/provider-options", "首页与搜索"),
    ("/api/v1/review-options", "首页与搜索"),
    ("/api/v1/provider-dashboard", "服务者工作台"),
    ("/api/v1/provider-schedule", "服务者工作台"),
    ("/api/v1/provider-schedule-slots", "服务者工作台"),
    ("/api/v1/provider-moments", "服务者工作台"),
    ("/api/v1/provider-reviews", "服务者工作台"),
    ("/api/v1/provider/location", "服务者工作台"),
    ("/api/v1/provider-applications", "入驻与实名"),
    ("/api/v1/identity", "入驻与实名"),
    ("/api/v1/provider-profile", "服务者与服务"),
    ("/api/v1/provider-services", "服务者与服务"),
    ("/api/v1/providers", "服务者与服务"),
    ("/api/v1/services", "服务者与服务"),
    ("/api/v1/orders", "订单与售后"),
    ("/api/v1/refund-requests", "订单与售后"),
    ("/api/v1/payments", "支付与钱包"),
    ("/api/v1/wallet", "支付与钱包"),
    ("/api/v1/earnings", "支付与钱包"),
    ("/api/v1/payout-methods", "支付与钱包"),
    ("/api/v1/withdrawals", "支付与钱包"),
    ("/api/v1/coupon-templates", "优惠券"),
    ("/api/v1/coupons", "优惠券"),
    ("/api/v1/membership", "会员"),
    ("/api/v1/moments", "动态与社交"),
    ("/api/v1/comments", "动态与社交"),
    ("/api/v1/favorites", "动态与社交"),
    ("/api/v1/reports", "内容与举报"),
    ("/api/v1/reviews", "评价"),
    ("/api/v1/news", "资讯"),
    ("/api/v1/conversations", "订单聊天"),
    ("/api/v1/messaging", "订单聊天"),
    ("/api/v1/support", "客服工单"),
    ("/api/v1/referrals", "分享推广"),
    ("/api/v1/location-search", "地址搜索"),
    ("/api/v1/media", "媒体资源"),
    ("/api/v1/app-releases", "安装包发布"),
    ("/api/v1/company-profile", "公开信息"),
    ("/terms", "公开信息"),
    ("/privacy", "公开信息"),
    ("/legal", "公开信息"),
)

SYSTEM_TAG_RULES: tuple[tuple[str, str], ...] = (
    ("/api/v1/health", "健康检查"),
    ("/api/v1/dev", "开发辅助"),
)

HTTP_METHODS = frozenset({"get", "post", "put", "patch", "delete", "head", "options", "trace"})


def _matching_rule(path: str, rules: tuple[tuple[str, str], ...]) -> str | None:
    """按最长路径前缀匹配接口所属业务模块。"""
    for prefix, module in sorted(rules, key=lambda item: len(item[0]), reverse=True):
        if path == prefix or path.startswith(f"{prefix}/"):
            return module
    return None


def classify_api_tag(path: str) -> str:
    """返回带调用端前缀的 OpenAPI 标签。"""
    normalized_path = path.split("?", 1)[0]
    if normalized_path.startswith("/admin/v1/") or normalized_path.startswith("/api/v1/admin/"):
        module = _matching_rule(normalized_path, ADMIN_TAG_RULES) or "其他管理功能"
        return f"管理端｜{module}"
    if normalized_path.startswith("/api/v1/"):
        system_module = _matching_rule(normalized_path, SYSTEM_TAG_RULES)
        if system_module:
            return f"系统｜{system_module}"
    module = _matching_rule(normalized_path, APP_TAG_RULES) or "其他"
    return f"App端｜{module}"


def assign_api_audience_tags(
    result: dict[str, Any], generator: Any, request: Any, public: bool
) -> dict[str, Any]:
    """为所有接口设置“调用端｜业务模块”标签并生成标签说明。"""
    used_tags: set[str] = set()
    for path, path_item in result.get("paths", {}).items():
        if not isinstance(path_item, dict):
            continue
        for method, operation in path_item.items():
            if method.lower() not in HTTP_METHODS or not isinstance(operation, dict):
                continue
            tag = classify_api_tag(path)
            operation["tags"] = [tag]
            used_tags.add(tag)

    tag_order = (
        [f"App端｜{module}" for _, module in APP_TAG_RULES]
        + [f"管理端｜{module}" for _, module in ADMIN_TAG_RULES]
        + [f"系统｜{module}" for _, module in SYSTEM_TAG_RULES]
    )
    ordered_tags = [tag for tag in dict.fromkeys(tag_order) if tag in used_tags]
    ordered_tags.extend(sorted(used_tags.difference(ordered_tags)))
    result["tags"] = [
        {
            "name": tag,
            "description": (
                "管理后台接口，需要管理员 Bearer 权限。"
                if tag.startswith("管理端｜")
                else "系统健康、开发辅助或公开元数据接口。"
                if tag.startswith("系统｜")
                else "App 用户、服务者或无需登录的公开业务接口。"
            ),
        }
        for tag in ordered_tags
    ]
    return result
