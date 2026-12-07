from __future__ import annotations

from rest_framework import serializers

from backend.media.api.serializers import MediaAssetSummarySerializer


class InterestTagResponseSerializer(serializers.Serializer):
    """兴趣标签配置。"""

    code = serializers.CharField(help_text="稳定兴趣标签代码")
    name = serializers.CharField(help_text="兴趣标签展示名称")
    category = serializers.CharField(help_text="兴趣标签分类")
    sort_order = serializers.IntegerField(help_text="标签展示排序值")


class CityOptionResponseSerializer(serializers.Serializer):
    """城市选项配置。"""

    code = serializers.CharField(help_text="稳定城市代码")
    name = serializers.CharField(help_text="城市展示名称")
    sort_order = serializers.IntegerField(help_text="城市展示排序值")


class TrustLevelResponseSerializer(serializers.Serializer):
    """安心用户等级预留信息。"""

    code = serializers.CharField(help_text="安心用户等级代码；当前仅预留")
    name = serializers.CharField(help_text="安心用户等级展示名；当前仅预留")
    updated_at = serializers.DateTimeField(allow_null=True, help_text="等级最近维护时间")


class ProfileResponseSerializer(serializers.Serializer):
    """当前用户个人资料响应。"""

    version = serializers.IntegerField(help_text="个人资料版本号，修改时用于并发控制")
    nickname = serializers.CharField(allow_null=True, help_text="个人昵称")
    avatar_media = MediaAssetSummarySerializer(
        allow_null=True,
        help_text="个人头像媒体摘要和临时展示地址",
    )
    gender = serializers.CharField(allow_null=True, help_text="性别，只能为 MALE 或 FEMALE")
    age = serializers.IntegerField(allow_null=True, help_text="用户填写年龄，范围 18 到 40")
    height_cm = serializers.IntegerField(
        allow_null=True,
        help_text="用户身高，单位厘米，范围 100 到 250",
    )
    occupation = serializers.CharField(help_text="公开职业展示名称，最多 50 个字符")
    city_code = serializers.CharField(help_text="城市稳定代码")
    city_name = serializers.CharField(allow_null=True, help_text="城市展示名称")
    signature = serializers.CharField(help_text="个性签名")
    interest_tags = InterestTagResponseSerializer(
        many=True,
        help_text="已选择的兴趣标签列表",
    )
    trust_level = TrustLevelResponseSerializer(help_text="安心用户等级预留信息")
    profile_completeness = serializers.IntegerField(help_text="个人资料完整度百分比")
    updated_at = serializers.DateTimeField(allow_null=True, help_text="个人资料最近更新时间")


class ProfileUpdateRequestSerializer(serializers.Serializer):
    """个人资料局部修改请求。"""

    expected_version = serializers.IntegerField(
        min_value=0,
        help_text="查询接口返回的资料版本号；首次创建资料时为 0",
    )
    nickname = serializers.CharField(
        required=False,
        allow_null=True,
        help_text="个人昵称，1 到 30 个字符，忽略大小写唯一",
    )
    avatar_media_id = serializers.CharField(
        required=False,
        allow_null=True,
        help_text="本人上传的 USER_PROFILE_AVATAR 媒体 ID；传 null 可清空头像",
    )
    gender = serializers.ChoiceField(
        choices=["MALE", "FEMALE"],
        required=False,
        allow_null=True,
        help_text="性别，只能为 MALE 或 FEMALE",
    )
    age = serializers.IntegerField(
        required=False,
        allow_null=True,
        min_value=18,
        max_value=40,
        help_text="用户填写年龄，范围 18 到 40",
    )
    height_cm = serializers.IntegerField(
        required=False,
        allow_null=True,
        min_value=100,
        max_value=250,
        help_text="用户身高，单位厘米，范围 100 到 250",
    )
    occupation = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=50,
        help_text="公开职业展示名称，最多 50 个字符",
    )
    city_code = serializers.CharField(
        required=False,
        help_text="城市稳定代码，例如 LZ",
    )
    signature = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=100,
        help_text="个性签名，最多 100 个字符",
    )
    interest_tag_codes = serializers.ListField(
        child=serializers.CharField(),
        required=False,
        allow_empty=True,
        help_text="兴趣标签代码列表，最多 5 个，传入时整体替换",
    )


class ProfileUpdateResponseSerializer(ProfileResponseSerializer):
    """个人资料修改响应。"""

    changed = serializers.BooleanField(help_text="本次请求是否产生实际资料变化")


class ProfileSummaryResponseSerializer(serializers.Serializer):
    """我的页面订单、收藏和关注数量汇总。"""

    order_count = serializers.IntegerField(help_text="当前用户作为下单人的订单总数")
    provider_order_count = serializers.IntegerField(help_text="当前用户作为服务者的订单总数")
    favorite_count = serializers.IntegerField(help_text="我的收藏总数")
    following_count = serializers.IntegerField(help_text="我的关注总数")
    follower_count = serializers.IntegerField(help_text="关注我的用户总数")
    order_status_counts = serializers.DictField(help_text="用户订单状态数量")
    provider_order_status_counts = serializers.DictField(help_text="服务者订单状态数量")


class ProfileShareSerializer(serializers.Serializer):
    """分享链接和未来微信分享卡片字段。"""

    link_url = serializers.CharField(help_text="复制链接使用的公开个人主页地址")
    title = serializers.CharField(help_text="微信分享标题，微信分享接入后使用")
    description = serializers.CharField(help_text="微信分享描述，微信分享接入后使用")


class ProfileSharePosterResponseSerializer(serializers.Serializer):
    """前端绘制个人分享海报所需的数据。"""

    brand_name = serializers.CharField(help_text="海报品牌行")
    brand_label = serializers.CharField(help_text="海报右上角品牌小字")
    slogan_line_1 = serializers.CharField(help_text="主文案第一行")
    slogan_line_2 = serializers.CharField(help_text="主文案第二行高亮文案")
    slogan_subtitle = serializers.CharField(help_text="主文案下方说明句")
    cover = MediaAssetSummarySerializer(
        allow_null=True,
        help_text="海报主视觉图；当前优先使用个人头像，没有头像时为空",
    )
    nickname = serializers.CharField(help_text="用户昵称；未填写时使用默认展示名")
    age = serializers.IntegerField(allow_null=True, help_text="用户填写年龄；未填写时为空")
    height_cm = serializers.IntegerField(
        allow_null=True,
        help_text="用户身高；未填写时为空",
    )
    occupation = serializers.CharField(help_text="公开职业展示名称，可为空字符串")
    city = serializers.CharField(help_text="城市展示名称，无配置时回退为城市代码")
    signature = serializers.CharField(help_text="个人个性签名，可为空字符串")
    interest_tags = serializers.ListField(
        child=serializers.CharField(),
        help_text="兴趣标签展示名称，最多 5 个",
    )
    profile_url = serializers.CharField(help_text="用户主页公开链接，用于生成二维码")
    qr_image_url = serializers.CharField(
        help_text="后端生成的二维码图片短期地址，可直接用图片组件加载",
    )
    qr_image_expires_at = serializers.CharField(
        help_text="二维码图片地址过期时间，格式 YYYY-MM-DD HH:mm:ss",
    )
    card_footer = serializers.CharField(help_text="卡片底部提示文案")
    bottom_slogan = serializers.CharField(help_text="海报底部标语")
    share = ProfileShareSerializer(help_text="复制链接和微信分享卡片字段")
