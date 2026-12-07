"""获取视频文字：先找字幕（含自动字幕），没有再下载音频用 Whisper 听写。"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import config
from errors import VideoSummaryError
from subtitles import (
    choose_format,
    choose_track,
    finalize_segments,
    format_timestamp,
    lang_label,
    parse_subtitle_bytes,
    render_transcript,
)

StatusFn = Callable[[str], None]

_AUDIO_EXTS = {
    ".m4a",
    ".mp3",
    ".webm",
    ".opus",
    ".ogg",
    ".wav",
    ".mp4",
    ".m4b",
    ".aac",
    ".flac",
    ".mkv",
}
_SUB_EXTS = {".json3", ".json", ".vtt", ".srt", ".ttml", ".srv1", ".srv2", ".srv3", ".xml"}
_WHISPER_MODELS: dict[str, object] = {}


@dataclass
class Transcript:
    title: str
    url: str
    source: str
    text: str

    def preview(self, max_lines: int = 12) -> str:
        lines = self.text.splitlines()
        head = lines[:max_lines]
        if len(lines) > max_lines:
            head.append(f"……（后面还有 {len(lines) - max_lines} 行）")
        return "\n".join(head)


def fetch_transcript(
    url: str,
    *,
    force_whisper: bool = False,
    whisper_model: str | None = None,
    on_status: StatusFn | None = None,
) -> Transcript:
    """下载字幕或听写音频，返回带时间戳的文字稿。"""
    ensure_tool_path()
    url = normalize_url(url)
    model_name = whisper_model or config.WHISPER_MODEL

    _say(on_status, "正在读取视频信息…")
    info, youtube_client = extract_info(url, on_status=on_status)
    title = _clean_title(str(info.get("title") or "未命名视频"))
    page_url = str(info.get("webpage_url") or url)
    _say(on_status, f"视频标题：{title}")

    if info.get("is_live"):
        raise VideoSummaryError("这是正在直播的视频。请等直播结束、有了回放之后再试。")

    segments: list[tuple[float, str]] | None = None
    source = ""

    # 关键流程：能拿到字幕就不用听写。字幕更快，也更接近视频里的原话。
    if not force_whisper:
        _say(on_status, "正在查找字幕…")
        track = choose_track(info)
        if track is None:
            _say(on_status, "这个视频没有字幕，改为听写声音。")
        else:
            lang, is_auto, formats = track
            kind = "自动生成的字幕" if is_auto else "视频自带字幕"
            _say(on_status, f"找到了{kind}（{lang_label(lang)}），正在下载…")
            try:
                segments = download_subtitles(
                    url,
                    lang=lang,
                    formats=formats,
                    youtube_client=youtube_client,
                )
            except VideoSummaryError as exc:
                _say(on_status, f"字幕没能读出来（{exc}），改为听写声音。")
                segments = None
            except Exception as exc:  # noqa: BLE001 — 字幕失败就改走听写，不让整个任务停在这里
                _say(on_status, f"字幕没能读出来（{_short(str(exc))}），改为听写声音。")
                segments = None
            if segments:
                source = f"{kind}（{lang_label(lang)}）"
            elif segments is not None:
                _say(on_status, "字幕是空的，改为听写声音。")
    else:
        _say(on_status, "已按要求跳过字幕，直接听写声音。")

    if not segments:
        whispered, language = transcribe_url(
            url,
            model_name=model_name,
            youtube_client=youtube_client,
            duration=info.get("duration"),
            on_status=on_status,
        )
        segments = whispered
        label = lang_label(language) if language else "未知语言"
        if force_whisper:
            source = f"语音转写（已跳过字幕，{label}）"
        else:
            source = f"语音转写（没有可用字幕，{label}）"

    text = render_transcript(segments)
    if not text.strip():
        raise VideoSummaryError("没有从这段视频里得到文字。请换一个有人说话的公开视频再试。")
    return Transcript(title=title, url=page_url, source=source, text=text)


def normalize_url(url: str) -> str:
    url = url.strip()
    if not url:
        raise VideoSummaryError("请先粘贴视频链接。")
    if url.startswith("www."):
        url = "https://" + url
    if not re.match(r"https?://", url, flags=re.I):
        raise VideoSummaryError(
            "链接格式不对。请粘贴完整网址，以 http:// 或 https:// 开头。\n"
            "例如：https://www.youtube.com/watch?v=jNQXAC9IVRw"
        )
    return url


def extract_info(url: str, on_status: StatusFn | None = None) -> tuple[dict, str | None]:
    """读取视频信息。YouTube 被拦住时，会换一种播放器接口再试。"""
    yt_dlp = _import_yt_dlp()
    from yt_dlp.utils import DownloadError

    clients: list[str | None] = [None]
    if _is_youtube(url):
        # 默认方式经常因为签名校验失败。换官方播放器接口再试。
        clients = [None, "android", "ios", "tv_embedded"]

    last_error: Exception | None = None
    for index, client in enumerate(clients):
        if index:
            _say(on_status, "默认方式被拦住了，正在换一种方式读取…")
        opts = _ydl_opts(youtube_client=client)
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=False)
        except VideoSummaryError:
            raise
        except DownloadError as exc:
            last_error = exc
            if _should_retry_client(exc):
                continue
            break
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            if _should_retry_client(exc):
                continue
            break

        if not info:
            last_error = VideoSummaryError("没有读到这个视频的信息。请检查链接是不是一个公开视频。")
            break
        if info.get("_type") == "playlist":
            raise VideoSummaryError(
                "这是一个播放列表或频道链接。请打开其中某一个视频，复制那个视频自己的链接再试。"
            )
        return info, client

    raise VideoSummaryError(_friendly_download_error(last_error))


def download_subtitles(
    url: str,
    *,
    lang: str,
    formats: list,
    youtube_client: str | None,
) -> list[tuple[float, str]]:
    fmt = choose_format(formats)
    if fmt is not None:
        try:
            raw = _read_subtitle_format(fmt)
            segments = parse_subtitle_bytes(raw)
            if segments:
                return segments
        except Exception:
            # 直接下载失败时，改让 yt-dlp 自己把字幕文件写出来。
            pass

    with tempfile.TemporaryDirectory(prefix="video-summary-subs-") as tmp:
        paths = _download_subs_via_ytdlp(url, lang, Path(tmp), youtube_client)
        for path in _prefer_subtitle_files(paths):
            try:
                segments = parse_subtitle_bytes(path.read_bytes())
            except Exception:
                continue
            if segments:
                return segments
    return []


def transcribe_url(
    url: str,
    *,
    model_name: str,
    youtube_client: str | None,
    duration: object,
    on_status: StatusFn | None,
) -> tuple[list[tuple[float, str]], str | None]:
    ensure_ffmpeg()
    seconds = _as_float(duration)
    if seconds and seconds >= 30 * 60:
        minutes = max(1, int(round(seconds / 60)))
        _say(on_status, f"这段视频大约 {minutes} 分钟，听写需要一些时间，请先放着别关窗口。")

    _say(on_status, "正在下载音频…")
    with tempfile.TemporaryDirectory(prefix="video-summary-audio-") as tmp:
        audio_path = download_audio(url, Path(tmp), youtube_client=youtube_client)
        _say(
            on_status,
            f"正在把声音转成文字（模型 {model_name}）。第一次使用会下载识别模型，可能要几分钟。",
        )
        return _run_whisper(audio_path, model_name, on_status)


def download_audio(url: str, directory: Path, *, youtube_client: str | None) -> Path:
    yt_dlp = _import_yt_dlp()
    from yt_dlp.utils import DownloadError

    last_error: Exception | None = None
    for fmt in ("bestaudio/best", "best"):
        for child in directory.iterdir():
            if child.is_file():
                child.unlink()
        opts = _ydl_opts(
            youtube_client=youtube_client,
            extra={
                "format": fmt,
                "outtmpl": str(directory / "audio.%(ext)s"),
                "overwrites": True,
            },
        )
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.download([url])
            return _find_audio(directory)
        except VideoSummaryError as exc:
            last_error = exc
        except DownloadError as exc:
            last_error = exc
        except Exception as exc:  # noqa: BLE001
            last_error = exc
    raise VideoSummaryError(_friendly_download_error(last_error))


def ensure_tool_path() -> None:
    """把常见的安装位置加进 PATH，这样能找到放在 ~/.local/bin 里的 ffmpeg。"""
    extras = [
        os.path.expanduser("~/.local/bin"),
        "/opt/homebrew/bin",
        "/usr/local/bin",
    ]
    parts = os.environ.get("PATH", "").split(os.pathsep)
    for folder in extras:
        if folder not in parts and os.path.isdir(folder):
            parts.insert(0, folder)
    os.environ["PATH"] = os.pathsep.join(parts)


def ensure_ffmpeg() -> None:
    ensure_tool_path()
    if shutil.which("ffmpeg") is None:
        raise VideoSummaryError(
            "没有找到 ffmpeg，所以没法处理视频里的声音。\n"
            "Mac 上可以打开「终端」，粘贴下面这行后回车安装：\n"
            "brew install ffmpeg\n"
            "装好之后，在终端运行 ffmpeg -version，能看到版本号就可以重新打开本工具。"
        )


def _run_whisper(
    audio_path: Path,
    model_name: str,
    on_status: StatusFn | None,
) -> tuple[list[tuple[float, str]], str | None]:
    # faster-whisper 打开音频时会传 metadata_errors。当前能装上的 PyAV 不认识这个参数，
    # 不处理的话听写会直接失败。这里在参数不被接受时去掉它再打开。
    _patch_pyav()
    model = _get_whisper_model(model_name)
    try:
        collected, language = _transcribe(model, audio_path, on_status, vad_filter=True)
    except VideoSummaryError:
        raise
    except Exception:
        # 有的环境没有静音检测模型，关掉再听一次。
        try:
            collected, language = _transcribe(model, audio_path, on_status, vad_filter=False)
        except VideoSummaryError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise VideoSummaryError(
                "语音转写失败了。请确认已经安装 ffmpeg，然后重试。\n"
                f"详细原因：{_short(str(exc))}"
            ) from exc
    if not collected:
        raise VideoSummaryError("没有从声音里听出人说话。可能这段视频没有讲话，或声音太小。")
    return finalize_segments(collected, rolling=False), language


def _transcribe(model, audio_path: Path, on_status: StatusFn | None, *, vad_filter: bool):
    segment_iter, info = model.transcribe(
        str(audio_path),
        beam_size=5,
        vad_filter=vad_filter,
        condition_on_previous_text=False,
    )
    collected: list[tuple[float, str]] = []
    last_reported = -30.0
    for segment in segment_iter:
        text = str(segment.text or "").strip()
        if not text:
            continue
        collected.append((float(segment.start), text))
        if float(segment.start) - last_reported >= 20:
            last_reported = float(segment.start)
            _say(on_status, f"已听到 {format_timestamp(segment.start)} …")
    language = getattr(info, "language", None)
    return collected, language


def _patch_pyav() -> None:
    import av

    if getattr(av.open, "_video_summary_patched", False):
        return
    original = av.open

    def open_compat(*args, **kwargs):
        try:
            return original(*args, **kwargs)
        except TypeError as exc:
            if "metadata_errors" not in kwargs or "metadata_errors" not in str(exc):
                raise
            kwargs.pop("metadata_errors", None)
            return original(*args, **kwargs)

    open_compat._video_summary_patched = True  # type: ignore[attr-defined]
    av.open = open_compat


def _get_whisper_model(model_name: str):
    # 少打一点英文提示：不上传使用统计，也不把「未登录 Hugging Face」当成警告刷出来。
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    os.environ.setdefault("HF_HUB_VERBOSITY", "error")
    cached = _WHISPER_MODELS.get(model_name)
    if cached is not None:
        return cached
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise VideoSummaryError(
            "没有安装语音识别组件 faster-whisper。请按 README 在虚拟环境里安装依赖后再试。"
        ) from exc
    try:
        model = WhisperModel(
            model_name,
            device=config.WHISPER_DEVICE,
            compute_type=config.WHISPER_COMPUTE_TYPE,
        )
    except Exception as exc:  # noqa: BLE001
        raise VideoSummaryError(
            f"加载语音识别模型「{model_name}」失败。请打开 config.py，把 WHISPER_MODEL 改成 tiny、base 或 small。\n"
            f"详细原因：{_short(str(exc))}"
        ) from exc
    _WHISPER_MODELS[model_name] = model
    return model


def _read_subtitle_format(fmt: dict) -> bytes:
    data = fmt.get("data")
    if data is not None:
        if isinstance(data, bytes):
            return data
        return str(data).encode("utf-8")
    url = fmt.get("url")
    if not url:
        raise VideoSummaryError("字幕地址是空的。")
    yt_dlp = _import_yt_dlp()
    with yt_dlp.YoutubeDL(_ydl_opts()) as ydl:
        response = ydl.urlopen(url)
        try:
            return response.read()
        finally:
            response.close()


def _download_subs_via_ytdlp(
    url: str,
    lang: str,
    directory: Path,
    youtube_client: str | None,
) -> list[Path]:
    yt_dlp = _import_yt_dlp()
    opts = _ydl_opts(
        youtube_client=youtube_client,
        extra={
            "skip_download": True,
            "writesubtitles": True,
            "writeautomaticsub": True,
            "subtitleslangs": [lang],
            "subtitlesformat": "json3/vtt/srt/best",
            "outtmpl": str(directory / "sub"),
        },
    )
    with yt_dlp.YoutubeDL(opts) as ydl:
        ydl.download([url])
    return [path for path in directory.iterdir() if path.is_file() and path.suffix.lower() in _SUB_EXTS]


def _prefer_subtitle_files(paths: list[Path]) -> list[Path]:
    order = {ext: index for index, ext in enumerate((".json3", ".json", ".vtt", ".srt", ".ttml", ".xml"))}

    def rank(path: Path) -> int:
        return order.get(path.suffix.lower(), 50)

    return sorted(paths, key=rank)


def _find_audio(directory: Path) -> Path:
    files = [
        path
        for path in directory.iterdir()
        if path.is_file() and path.suffix.lower() in _AUDIO_EXTS and path.stat().st_size > 0
    ]
    if not files:
        raise VideoSummaryError("音频没有下载成功。请确认这个视频是公开的、里面有声音。")
    audio = max(files, key=lambda path: path.stat().st_size)
    if audio.stat().st_size < 1000:
        raise VideoSummaryError("下载到的音频文件太小，可能不是有效的声音。请换一个视频再试。")
    return audio


class _SilentLogger:
    """吃掉 yt-dlp 的英文日志，避免和中文提示混在一起。"""

    def debug(self, msg, *args, **kwargs):
        return None

    def info(self, msg, *args, **kwargs):
        return None

    def warning(self, msg, *args, **kwargs):
        return None

    def error(self, msg, *args, **kwargs):
        return None


def _ydl_opts(youtube_client: str | None = None, extra: dict | None = None) -> dict:
    ensure_tool_path()
    opts: dict = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "noplaylist": True,
        "socket_timeout": 30,
        "retries": 3,
        "extractor_retries": 2,
        "geo_bypass": True,
        "cachedir": False,
        "logger": _SilentLogger(),
    }
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        opts["ffmpeg_location"] = str(Path(ffmpeg).parent)
    if youtube_client:
        opts["extractor_args"] = {"youtube": {"player_client": [youtube_client]}}
    if extra:
        opts.update(extra)
    return opts


def _import_yt_dlp():
    try:
        import yt_dlp
    except ImportError as exc:
        raise VideoSummaryError("没有安装 yt-dlp。请按 README 在虚拟环境里安装依赖后再试。") from exc
    return yt_dlp


def _is_youtube(url: str) -> bool:
    lowered = url.lower()
    return "youtube.com" in lowered or "youtu.be" in lowered


def _should_retry_client(exc: Exception) -> bool:
    lowered = str(exc).lower()
    keys = (
        "javascript",
        "js runtime",
        "signature",
        "n sig",
        "n-sig",
        "not a bot",
        "confirm you're not a bot",
        "failed to extract",
        "unable to extract",
        "nsig",
    )
    return any(key in lowered for key in keys)


def _friendly_download_error(exc: Exception | None) -> str:
    if exc is None:
        return "没有读到这个视频。请检查链接是不是完整、视频是不是公开的。"
    if isinstance(exc, VideoSummaryError):
        return str(exc)
    text = str(exc)
    lowered = text.lower()
    if "unsupported url" in lowered or "not a valid url" in lowered:
        return "这个链接无法识别。请粘贴一个视频页面的完整网址（以 http:// 或 https:// 开头）。"
    if "private video" in lowered or "video is private" in lowered:
        return "这个视频是私密的，工具访问不到。请换一个公开视频。"
    if "video unavailable" in lowered or "this video is unavailable" in lowered or "has been removed" in lowered:
        return "这个视频不存在，或已经无法观看。请检查链接。"
    if "sign in" in lowered or "confirm your age" in lowered or "not a bot" in lowered:
        return (
            "视频网站拒绝了这次访问（需要登录、验证年龄，或把请求当成了机器人）。"
            "请换一个公开视频，或稍后再试。"
        )
    if "playlist" in lowered and "not exist" not in lowered:
        return "这看起来是播放列表而不是单个视频。请复制某一个视频自己的链接。"
    if "timed out" in lowered or "network" in lowered or "urlopen error" in lowered or "connection" in lowered:
        return "网络连接失败，没有拿到视频。请检查网络后再试。"
    if "403" in lowered or "401" in lowered:
        return "网站拒绝了下载请求。可以稍后再试，或换一个视频链接。"
    if "ffmpeg" in lowered:
        return "处理声音时需要 ffmpeg，但调用失败了。请确认终端里运行 ffmpeg -version 能看到版本号。"
    return f"读取视频时失败了：{_short(text)}"


def _clean_title(title: str) -> str:
    title = re.sub(r"\s+", " ", title).replace("#", "").strip()
    return title or "未命名视频"


def _short(text: str, limit: int = 180) -> str:
    text = re.sub(r"\x1b\[[0-9;]*m", "", text)
    text = " ".join(text.split())
    text = re.sub(r"^ERROR:\s*", "", text)
    if len(text) > limit:
        return text[:limit] + "…"
    return text


def _as_float(value: object) -> float | None:
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _say(on_status: StatusFn | None, message: str) -> None:
    if on_status is not None:
        on_status(message)
