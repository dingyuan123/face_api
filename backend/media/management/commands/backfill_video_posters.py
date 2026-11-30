"""为存量动态视频补生成首帧封面。"""

from __future__ import annotations

from hashlib import sha256

from django.conf import settings
from django.core.management.base import BaseCommand

from backend.media.models import MediaAsset
from backend.media.services import open_media, upload_image
from backend.media.video import (
    VideoProcessingUnavailableError,
    VideoRemuxError,
    extract_video_poster,
)


class Command(BaseCommand):
    """幂等补全动态视频海报，供历史数据修复和上线前初始化。"""

    help = "为没有首帧封面的动态视频生成 JPEG 海报。"

    def handle(self, *args: object, **options: object) -> None:
        created_count = 0
        skipped_count = 0
        failed_count = 0
        for asset in MediaAsset.objects.filter(
            purpose=MediaAsset.Purpose.MOMENT_VIDEO,
            status=MediaAsset.Status.AVAILABLE,
        ).iterator():
            if asset.poster_media_id and asset.poster_media.status == MediaAsset.Status.AVAILABLE:
                skipped_count += 1
                continue
            try:
                video_data = open_media(asset).read()
                poster_data = extract_video_poster(
                    video_data,
                    ffmpeg_path=settings.MOMENT_VIDEO_FFMPEG_PATH,
                    capture_seconds=settings.MOMENT_VIDEO_POSTER_CAPTURE_SECONDS,
                )
                poster_result = upload_image(
                    user=asset.owner,
                    purpose=MediaAsset.Purpose.MOMENT_IMAGE,
                    data=poster_data,
                    idempotency_key=f"poster:{sha256(video_data).hexdigest()}"[:128],
                )
                asset.poster_media = poster_result.asset
                asset.save(update_fields=["poster_media"])
                created_count += 1
            except (VideoProcessingUnavailableError, VideoRemuxError, OSError):
                failed_count += 1
        self.stdout.write(
            self.style.SUCCESS(
                f"视频海报补全完成：新增 {created_count}，已有 {skipped_count}，失败 {failed_count}。"
            )
        )
