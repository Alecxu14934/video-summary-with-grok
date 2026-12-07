"""把「拿到文字稿」和「生成摘要」串成一次完整任务。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import config
from errors import VideoSummaryError
from summarize import api_key_configured, summarize_transcript
from transcript import Transcript, fetch_transcript

_INVALID_FILENAME = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')


@dataclass
class SummaryResult:
    title: str
    url: str
    source: str
    transcript: str
    summary: str
    markdown: str
    note: str | None


def run(
    url: str,
    *,
    force_whisper: bool = False,
    whisper_model: str | None = None,
    on_status=None,
) -> SummaryResult:
    if not api_key_configured():
        _say(on_status, "还没有检测到 API 密钥。会先把视频文字准备好，生成摘要时再提示你怎么填写。")

    transcript = fetch_transcript(
        url,
        force_whisper=force_whisper,
        whisper_model=whisper_model,
        on_status=on_status,
    )
    _say(
        on_status,
        f"文字稿已准备好，共 {len(transcript.text)} 个字符。来源：{transcript.source}。",
    )
    try:
        summary, note = summarize_transcript(transcript.title, transcript.text, on_status=on_status)
    except VideoSummaryError as exc:
        # 文字稿已经在手里。报错时一并带上，界面可以把它展示出来。
        exc.transcript = transcript
        raise
    markdown = build_markdown(
        title=transcript.title,
        url=transcript.url,
        source=transcript.source,
        summary=summary,
        note=note,
    )
    return SummaryResult(
        title=transcript.title,
        url=transcript.url,
        source=transcript.source,
        transcript=transcript.text,
        summary=summary,
        markdown=markdown,
        note=note,
    )


def build_markdown(*, title: str, url: str, source: str, summary: str, note: str | None) -> str:
    lines = [
        f"# {title}",
        "",
        f"- 链接：<{url}>",
        f"- 文字来源：{source}",
        "",
        summary.strip(),
        "",
    ]
    if note:
        lines.append(f"> 注意：{note}")
        lines.append("")
    lines.append("---")
    lines.append(f"*由视频摘要小工具生成，模型：{config.GROK_MODEL}*")
    lines.append("")
    return "\n".join(lines)


def save_markdown(markdown: str, title: str, output: str | None = None) -> Path:
    """把摘要写成 Markdown 文件，返回保存路径。"""
    if output:
        path = Path(output).expanduser()
        if not path.is_absolute():
            path = Path.cwd() / path
        if path.is_dir():
            path = path / f"{safe_stem(title)}.md"
    else:
        directory = config.ROOT / "outputs"
        directory.mkdir(parents=True, exist_ok=True)
        path = _unique_path(directory / f"{safe_stem(title)}.md")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(markdown, encoding="utf-8")
    return path


def safe_stem(title: str) -> str:
    stem = _INVALID_FILENAME.sub("_", title)
    stem = re.sub(r"\s+", " ", stem).strip(" ._")
    if not stem or stem in {".", ".."}:
        stem = "视频摘要"
    return stem[:50]


def _unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    for index in range(2, 100):
        candidate = path.with_name(f"{path.stem}_{index}{path.suffix}")
        if not candidate.exists():
            return candidate
    return path.with_name(f"{path.stem}_new{path.suffix}")


def _say(on_status, message: str) -> None:
    if on_status is not None:
        on_status(message)


# 让调用方可以从 pipeline 拿到文字稿类型，避免循环引用时再导入。
__all__ = [
    "SummaryResult",
    "Transcript",
    "build_markdown",
    "run",
    "safe_stem",
    "save_markdown",
]
