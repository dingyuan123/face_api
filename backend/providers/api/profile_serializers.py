from __future__ import annotations

from rest_framework import serializers

from backend.media.api.serializers import MediaAssetSummarySerializer


class ProviderCategoryDisplaySerializer(serializers.Serializer):
    """服务者资料类目代码和中文展示信息。"""

    code = serializers.CharField(help_text="服务类目稳定代码")
    name = serializers.CharField(allow_null=True, help_text="服务类目中文名称")
    sort_order = serializers.IntegerField(help_text="类目展示排序值")
    is_missing = serializers.BooleanField(help_text="当前配置中是否不存在该类目")


class ProviderTagDisplaySerializer(serializers.Serializer):
    """服务者资料标签代码和中文展示信息。"""

    code = serializers.CharField(help_text="服务者标签稳定代码")
    name = serializers.CharField(allow_null=True, help_text="服务者标签中文名称")
    category = serializers.CharField(help_text="服务者标签分类")
    sort_order = serializers.IntegerField(help_text="标签展示排序值")
    is_missing = serializers.BooleanField(help_text="当前配置中是否不存在该标签")


class ProviderProfileInputSerializer(serializers.Serializer):
    """服务者资料修改请求。"""

    expected_version = serializers.IntegerField(
        min_value=0,
        help_text="查询接口返回的服务者资料版本号；首次创建资料时为 0",
    )
    nickname = serializers.CharField(
        required=False,
        help_text="统一公开展示昵称，1 到 30 个字符，全平台忽略大小写唯一",
    )
    signature = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=100,
        help_text="统一公开展示个性签名，最多 100 个字符",
    )
    introduction = serializers.CharField(
        required=False,
        help_text="服务者个人介绍，长度由服务端配置，与服务者申请个人简介一致",
    )
    gender = serializers.ChoiceField(
        choices=["MALE", "FEMALE"],
        required=False,
        allow_null=True,
        help_text="共享公开展示性别",
    )
    age = serializers.IntegerField(
        required=False,
        allow_null=True,
        min_value=18,
        max_value=40,
        help_text="共享年龄，范围 18 到 40",
    )
    height_cm = serializers.IntegerField(
        required=False,
        allow_null=True,
        min_value=100,
        max_value=250,
        help_text="共享身高，单位厘米，范围 100 到 250",
    )
    occupation = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=50,
        help_text="共享公开展示职业，最多 50 个字符",
    )
    accept_orders = serializers.BooleanField(
        required=False,
        help_text="是否接受新预约；关闭后不影响已有订单",
    )
    avatar_media_id = serializers.CharField(
        required=False,
        help_text="共享公开展示头像，可复用用户头像或申请阶段头像媒体 ID",
    )
    photo_media_ids = serializers.ListField(
        child=serializers.CharField(),
        required=False,
        help_text="服务者照片墙媒体 ID，可复用申请阶段生活照，必须为 3 到 9 张",
    )
    wechat_id = serializers.CharField(
        write_only=True,
        required=False,
        allow_blank=True,
        max_length=64,
        help_text="服务者微信号；仅写入并加密保存，不返回明文",
    )
    wechat_qr_media_id = serializers.CharField(
        required=False,
        allow_blank=True,
        help_text="服务者微信二维码媒体 ID；仅保存引用，不返回明文",
    )
    category_codes = serializers.ListField(
        child=serializers.CharField(),
        required=False,
        help_text="服务类目代码列表，至少选择 1 个",
    )
    tag_codes = serializers.ListField(
        child=serializers.CharField(),
        required=False,
        help_text="服务者标签代码列表，最多 8 个",
    )


class ProviderProfileResponseSerializer(serializers.Serializer):
    """服务者资料安全响应。"""

    version = serializers.IntegerField(help_text="服务者资料版本号")
    nickname = serializers.CharField(allow_null=True, help_text="服务者昵称")
    signature = serializers.CharField(help_text="服务者个性签名")
    introduction = serializers.CharField(help_text="服务者个人介绍")
    gender = serializers.CharField(allow_null=True, help_text="共享公开展示性别")
    age = serializers.IntegerField(allow_null=True, help_text="共享年龄")
    height_cm = serializers.IntegerField(allow_null=True, help_text="共享身高，单位厘米")
    occupation = serializers.CharField(help_text="共享公开展示职业")
    accept_orders = serializers.BooleanField(help_text="是否接受新预约")
    avatar_media = MediaAssetSummarySerializer(
        allow_null=True,
        help_text="服务者头像媒体摘要和临时展示地址",
    )
    photo_media = MediaAssetSummarySerializer(
        many=True,
        help_text="服务者照片墙媒体摘要列表",
    )
    category_codes = serializers.ListField(
        child=serializers.CharField(),
        help_text="服务者资料关联的服务类目代码",
    )
    tag_codes = serializers.ListField(
        child=serializers.CharField(),
        help_text="服务者资料标签代码",
    )
    categories = ProviderCategoryDisplaySerializer(
        many=True,
        help_text="服务者资料类目代码和中文名称",
    )
    tags = ProviderTagDisplaySerializer(
        many=True,
        help_text="服务者资料标签代码、名称和分类",
    )
    wechat_id = serializers.CharField(
        allow_null=True,
        help_text="服务者微信号；仅服务者本人资料接口回显",
    )
    wechat_qr_media = MediaAssetSummarySerializer(
        allow_null=True,
        help_text="服务者微信二维码媒体；仅服务者本人资料接口回显",
    )
    wechat_contact_configured = serializers.BooleanField(
        help_text="是否已维护微信联系方式",
    )
    wechat_qr_configured = serializers.BooleanField(
        help_text="是否已维护微信二维码",
    )
    updated_at = serializers.DateTimeField(allow_null=True, help_text="资料最近更新时间")


class ProviderProfileUpdateResponseSerializer(ProviderProfileResponseSerializer):
    """服务者资料修改响应。"""

    changed = serializers.BooleanField(help_text="本次请求是否产生实际资料变化")
