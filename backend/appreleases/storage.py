"""安卓安装包文件存储适配边界。"""

from __future__ import annotations

from django.core.files.storage import default_storage
from django.core.files.uploadedfile import UploadedFile


def build_storage_key(*, release_no: str) -> str:
    """生成不暴露原始文件名的安装包存储键。"""

    return f"app-releases/{release_no}.apk"


def save_upload(storage_key: str, uploaded: UploadedFile) -> str:
    """保存安卓安装包并返回最终存储键。"""

    uploaded.seek(0)
    return default_storage.save(storage_key, uploaded)


def open_release(storage_key: str):
    """以二进制只读方式打开已保存安装包。"""

    return default_storage.open(storage_key, mode="rb")


def delete_release(storage_key: str) -> None:
    """删除本地或对象存储中的安装包对象。"""

    if default_storage.exists(storage_key):
        default_storage.delete(storage_key)
