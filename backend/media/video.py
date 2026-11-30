"""动态视频 MP4 容器元数据安全解析。"""

from __future__ import annotations

import shutil
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from struct import unpack
from tempfile import TemporaryDirectory


class InvalidMp4Error(ValueError):
    """MP4 文件结构或视频轨道元数据无效。"""


class VideoProcessingUnavailableError(RuntimeError):
    """视频无损重封装工具不可用。"""


class VideoRemuxError(RuntimeError):
    """视频 faststart 无损重封装失败。"""


@dataclass(frozen=True)
class VideoMetadata:
    """视频尺寸、时长、编码和封装位置元数据。"""

    width: int
    height: int
    duration_ms: int
    video_codec: str
    audio_codec: str
    is_faststart: bool


CONTAINER_BOX_TYPES = frozenset({"moov", "trak", "mdia", "minf", "stbl"})


def _read_boxes(data: bytes, start: int, end: int) -> Iterator[tuple[str, int, int]]:
    offset = start
    while offset < end:
        if end - offset < 8:
            raise InvalidMp4Error("MP4 box 头部不完整")
        box_size = unpack(">I", data[offset : offset + 4])[0]
        box_type = data[offset + 4 : offset + 8].decode("ascii", errors="strict")
        header_size = 8
        if box_size == 1:
            if end - offset < 16:
                raise InvalidMp4Error("MP4 扩展 box 大小不完整")
            box_size = unpack(">Q", data[offset + 8 : offset + 16])[0]
            header_size = 16
        elif box_size == 0:
            box_size = end - offset
        if box_size < header_size or offset + box_size > end:
            raise InvalidMp4Error("MP4 box 大小无效")
        yield box_type, offset + header_size, offset + box_size
        offset += box_size


def _parse_mvhd(payload: bytes) -> tuple[int, int]:
    if len(payload) < 4:
        raise InvalidMp4Error("MP4 mvhd 不完整")
    version = payload[0]
    offset = 4
    if version == 1:
        offset += 16
        if len(payload) < offset + 12:
            raise InvalidMp4Error("MP4 mvhd 时间信息不完整")
        timescale = unpack(">I", payload[offset : offset + 4])[0]
        duration = unpack(">Q", payload[offset + 4 : offset + 12])[0]
    else:
        offset += 8
        if len(payload) < offset + 8:
            raise InvalidMp4Error("MP4 mvhd 时间信息不完整")
        timescale = unpack(">I", payload[offset : offset + 4])[0]
        duration = unpack(">I", payload[offset + 4 : offset + 8])[0]
    if timescale <= 0 or duration <= 0:
        raise InvalidMp4Error("MP4 视频时长无效")
    return timescale, duration


def _parse_tkhd_dimensions(payload: bytes) -> tuple[int, int]:
    if len(payload) < 4:
        raise InvalidMp4Error("MP4 tkhd 不完整")
    version = payload[0]
    if version == 1:
        dimension_offset = 88
    else:
        dimension_offset = 76
    if len(payload) < dimension_offset + 8:
        raise InvalidMp4Error("MP4 轨道尺寸不完整")
    width_fixed = unpack(">I", payload[dimension_offset : dimension_offset + 4])[0]
    height_fixed = unpack(">I", payload[dimension_offset + 4 : dimension_offset + 8])[0]
    return round(width_fixed / 65536), round(height_fixed / 65536)


def _find_box_bounds(
    data: bytes,
    start: int,
    end: int,
    target_type: str,
) -> Iterator[tuple[int, int]]:
    """递归查找 MP4 容器中的目标 box，不复制媒体数据。"""
    for box_type, payload_start, payload_end in _read_boxes(data, start, end):
        if box_type == target_type:
            yield payload_start, payload_end
        if box_type in CONTAINER_BOX_TYPES:
            yield from _find_box_bounds(data, payload_start, payload_end, target_type)


def _parse_stsd_codecs(payload: bytes) -> set[str]:
    """读取 MP4 sample description 中的轨道编码 fourcc。"""
    if len(payload) < 8:
        raise InvalidMp4Error("MP4 stsd 不完整")
    entry_count = unpack(">I", payload[4:8])[0]
    offset = 8
    codecs: set[str] = set()
    for _ in range(entry_count):
        if len(payload) < offset + 8:
            raise InvalidMp4Error("MP4 编码轨道信息不完整")
        entry_size = unpack(">I", payload[offset : offset + 4])[0]
        entry_type = payload[offset + 4 : offset + 8].decode("ascii", errors="strict")
        if entry_size < 8 or offset + entry_size > len(payload):
            raise InvalidMp4Error("MP4 编码轨道大小无效")
        codecs.add(entry_type)
        offset += entry_size
    return codecs


def parse_mp4_video_metadata(data: bytes) -> VideoMetadata:
    """读取 MP4 视频真实时长和轨道尺寸，不接受客户端声明的元数据。"""
    try:
        has_ftyp = False
        has_mdat = False
        is_faststart = False
        moov_bounds: tuple[int, int] | None = None
        for box_type, payload_start, payload_end in _read_boxes(data, 0, len(data)):
            if box_type == "ftyp":
                has_ftyp = True
            elif box_type == "moov":
                if moov_bounds is not None:
                    raise InvalidMp4Error("MP4 包含多个 moov box")
                moov_bounds = (payload_start, payload_end)
                is_faststart = not has_mdat
            elif box_type == "mdat":
                has_mdat = True
    except UnicodeDecodeError as exc:
        raise InvalidMp4Error("MP4 box 类型无效") from exc
    if not has_ftyp or moov_bounds is None:
        raise InvalidMp4Error("文件不是可解析的 MP4 视频")
    moov_start, moov_end = moov_bounds
    try:
        mvhd_bounds: tuple[int, int] | None = None
        for box_type, payload_start, payload_end in _read_boxes(
            data,
            moov_start,
            moov_end,
        ):
            if box_type == "mvhd":
                mvhd_bounds = (payload_start, payload_end)
    except UnicodeDecodeError as exc:
        raise InvalidMp4Error("MP4 moov box 类型无效") from exc
    if mvhd_bounds is None:
        raise InvalidMp4Error("MP4 缺少视频时长信息")
    timescale, duration = _parse_mvhd(data[mvhd_bounds[0] : mvhd_bounds[1]])
    dimensions: list[tuple[int, int]] = []
    for box_type, payload_start, payload_end in _read_boxes(data, moov_start, moov_end):
        if box_type != "trak":
            continue
        for track_box_type, track_start, track_end in _read_boxes(
            data,
            payload_start,
            payload_end,
        ):
            if track_box_type != "tkhd":
                continue
            width, height = _parse_tkhd_dimensions(data[track_start:track_end])
            if width > 0 and height > 0:
                dimensions.append((width, height))
    if not dimensions:
        raise InvalidMp4Error("MP4 缺少视频轨道尺寸")
    width, height = max(dimensions, key=lambda item: item[0] * item[1])
    duration_ms = round(duration * 1000 / timescale)
    if duration_ms <= 0:
        raise InvalidMp4Error("MP4 视频时长无效")
    codecs: set[str] = set()
    for stsd_start, stsd_end in _find_box_bounds(
        data,
        moov_start,
        moov_end,
        "stsd",
    ):
        codecs.update(_parse_stsd_codecs(data[stsd_start:stsd_end]))
    return VideoMetadata(
        width=width,
        height=height,
        duration_ms=duration_ms,
        video_codec="H264" if "avc1" in codecs else "",
        audio_codec="AAC" if "mp4a" in codecs else "",
        is_faststart=is_faststart,
    )


def remux_mp4_faststart(
    data: bytes,
    *,
    ffmpeg_path: str = "ffmpeg",
    timeout_seconds: int = 120,
) -> bytes:
    """使用 FFmpeg 复制音视频流并把 moov 移到 MP4 文件头部。"""
    executable = shutil.which(ffmpeg_path)
    if executable is None and Path(ffmpeg_path).is_file():
        executable = ffmpeg_path
    if executable is None:
        raise VideoProcessingUnavailableError("服务器未安装 FFmpeg")
    with TemporaryDirectory(prefix="moment-video-") as temporary_directory:
        input_path = Path(temporary_directory) / "input.mp4"
        output_path = Path(temporary_directory) / "output.mp4"
        input_path.write_bytes(data)
        try:
            completed = subprocess.run(
                [
                    executable,
                    "-y",
                    "-i",
                    str(input_path),
                    "-c",
                    "copy",
                    "-movflags",
                    "+faststart",
                    str(output_path),
                ],
                capture_output=True,
                check=False,
                timeout=timeout_seconds,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise VideoRemuxError("视频 faststart 处理失败") from exc
        if completed.returncode != 0 or not output_path.exists():
            raise VideoRemuxError("视频 faststart 处理失败")
        remuxed_data = output_path.read_bytes()
    try:
        parse_mp4_video_metadata(remuxed_data)
    except InvalidMp4Error as exc:
        raise VideoRemuxError("视频 faststart 处理结果无效") from exc
    return remuxed_data


def extract_video_poster(
    data: bytes,
    *,
    ffmpeg_path: str = "ffmpeg",
    capture_seconds: int = 1,
    timeout_seconds: int = 30,
) -> bytes:
    """使用 FFmpeg 截取视频首帧附近画面并输出 JPEG 封面。"""
    executable = shutil.which(ffmpeg_path)
    if executable is None and Path(ffmpeg_path).is_file():
        executable = ffmpeg_path
    if executable is None:
        raise VideoProcessingUnavailableError("服务器未安装 FFmpeg")
    capture_points = [max(0, capture_seconds)]
    if capture_points[0] > 0:
        capture_points.append(0)
    with TemporaryDirectory(prefix="moment-poster-") as temporary_directory:
        input_path = Path(temporary_directory) / "input.mp4"
        output_path = Path(temporary_directory) / "poster.jpg"
        input_path.write_bytes(data)
        for capture_point in capture_points:
            try:
                completed = subprocess.run(
                    [
                        executable,
                        "-y",
                        "-ss",
                        str(capture_point),
                        "-i",
                        str(input_path),
                        "-frames:v",
                        "1",
                        "-update",
                        "1",
                        "-f",
                        "image2",
                        "-vcodec",
                        "mjpeg",
                        "-q:v",
                        "2",
                        str(output_path),
                    ],
                    capture_output=True,
                    check=False,
                    timeout=timeout_seconds,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise VideoRemuxError("视频封面截取失败") from exc
            if completed.returncode == 0 and output_path.exists():
                poster_data = output_path.read_bytes()
                if poster_data.startswith(b"\xff\xd8\xff"):
                    return poster_data
    raise VideoRemuxError("视频封面截取失败")
