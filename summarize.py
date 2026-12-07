"""把带时间戳的文字稿发给 Grok，生成中文摘要。"""

from __future__ import annotations

import os
import re

import config
from errors import VideoSummaryError

# 密钥没填时给使用者看的说明。步骤和 README 一致。
MISSING_KEY_MESSAGE = """还没有填写 Grok 的 API 密钥，所以没法生成摘要。

请按下面做一次即可：
1. 打开 https://console.x.ai 并登录。
2. 充值至少 5 美元（这是最低金额，没用完会留在账户里）。充值时如果开着「自动充值」，请关掉。
3. 创建一个 API Key，复制那串以 xai- 开头的字符。
4. 用文本编辑器打开本项目里的 .env 文件，把密钥贴在等号后面，保存。整个文件里这一行应类似（不要加引号）：
   XAI_API_KEY=xai-你的密钥
5. 重新运行本工具。"""

_PLACEHOLDERS = {"your_key_here", "your-key-here", "在这里粘贴密钥", "xai-你的密钥"}

_SYSTEM_PROMPT = (
    "你是一个视频摘要助手。你只根据用户给出的文字稿写中文摘要，"
    "不编造文字稿里没有的情节、数字或结论。"
    "如果文字稿是外文，摘要和时间线也必须用中文。"
)

_SINGLE_USER = """请根据下面的视频文字稿写一份中文摘要。

视频标题：{title}

写作要求：
1. 先写一行「## 整体总结」，接着用 3 到 5 句中文概括整支视频在讲什么。
2. 再写一行「## 时间线」。按时间从早到晚，每一行写成「MM:SS 这一时刻讲了什么」。
   例如：03:12 解释了为什么这一步不能跳过
   超过 1 小时时写成「H:MM:SS」。行首不要加项目符号。
3. 时间必须来自文字稿里已有的时间，不要自己编时间。
4. 时间线只保留关键节点。内容较长时控制在 5 到 20 条；视频很短时可以少于 5 条。
5. 不要写开场白，不要用代码块把全文包起来。

文字稿：
{transcript}
"""

_CHUNK_USER = """下面是一支视频文字稿的第 {index}/{total} 段。请只提取这一段里的关键时间点，用中文。

每一行格式：MM:SS 这一时刻讲了什么
超过 1 小时写成 H:MM:SS。
不要写整体总结，不要写开场白。时间必须来自这一段原文。
这一段大约写 4 到 10 条；内容很少就少写几条。

文字稿：
{chunk}
"""

_MERGE_USER = """下面是同一支视频分段提取出的时间点。请整理成最终的中文摘要。

视频标题：{title}

要求：
1. 先写一行「## 整体总结」，用 3 到 5 句话概括整支视频。
2. 再写一行「## 时间线」。把下面的时间点合并、去重，按时间从早到晚排列。
   每一行格式：MM:SS 这一时刻讲了什么
   超过 1 小时写成 H:MM:SS。行首不要加项目符号。
3. 不要编造下面没有出现的内容，也不要发明新的时间点。
4. 时间线一般 8 到 20 条；材料很少时可以更短。
5. 不要用代码块包裹，不要写开场白。

分段时间点：
{parts}
"""

_TRUNCATION_NOTE = "视频比较长，摘要只覆盖了文字稿的前面一部分，后面的内容没有送去总结。"


def api_key_configured() -> bool:
    return bool(_read_api_key())


def summarize_transcript(title: str, transcript: str, on_status=None) -> tuple[str, str | None]:
    """返回 (摘要正文, 给用户看的备注)。密钥缺失时抛出中文说明。"""
    # 先确认密钥。没有密钥就停在这里，不去请求付费接口。
    key = require_api_key()
    note = None
    text = transcript.strip()
    limit = config.CHUNK_CHARS * config.MAX_CHUNKS
    if len(text) > limit:
        # 文字稿太长时只保留前面一部分，并在结果里说明被截断了。
        text = text[:limit]
        cut = text.rfind("\n")
        if cut > int(limit * 0.5):
            text = text[:cut]
        note = _TRUNCATION_NOTE
        _say(on_status, "文字稿较长，只取前面一部分生成摘要。")

    chunks = split_chunks(text, config.CHUNK_CHARS)
    client = _make_client(key)
    if len(chunks) == 1:
        _say(on_status, "正在请 Grok 生成中文摘要…")
        summary = _chat(client, _SINGLE_USER.format(title=title, transcript=chunks[0]))
        return _strip_fences(summary), note

    _say(on_status, f"文字稿比较长，分成 {len(chunks)} 段发给 Grok…")
    pieces: list[str] = []
    for index, chunk in enumerate(chunks, start=1):
        _say(on_status, f"正在整理第 {index}/{len(chunks)} 段…")
        piece = _chat(client, _CHUNK_USER.format(index=index, total=len(chunks), chunk=chunk))
        pieces.append(piece.strip())
    _say(on_status, "正在合并成完整摘要…")
    summary = _chat(client, _MERGE_USER.format(title=title, parts="\n\n".join(pieces)))
    return _strip_fences(summary), note


def require_api_key() -> str:
    key = _read_api_key()
    if not key:
        raise VideoSummaryError(MISSING_KEY_MESSAGE)
    return key


def split_chunks(text: str, chunk_chars: int) -> list[str]:
    """按行切开，避免把一个时间戳从中间截断。"""
    lines = text.splitlines() or [text]
    chunks: list[str] = []
    buf: list[str] = []
    size = 0
    for line in lines:
        extra = len(line) + 1
        if buf and size + extra > chunk_chars:
            chunks.append("\n".join(buf))
            buf = []
            size = 0
        buf.append(line)
        size += extra
    if buf:
        chunks.append("\n".join(buf))
    return chunks or [text]


def _read_api_key() -> str:
    _load_dotenv()
    raw = os.getenv("XAI_API_KEY", "") or ""
    key = raw.strip().strip('"').strip("'")
    if key.lower() in _PLACEHOLDERS:
        return ""
    return key


def _load_dotenv() -> None:
    try:
        from dotenv import load_dotenv
    except ImportError as exc:
        raise VideoSummaryError("没有安装 python-dotenv。请按 README 安装依赖后再试。") from exc
    # 不覆盖系统里已经设置好的环境变量。
    load_dotenv(config.ROOT / ".env")


def _make_client(key: str):
    try:
        from openai import OpenAI
    except ImportError as exc:
        raise VideoSummaryError("没有安装 openai 这个库。请按 README 安装依赖后再试。") from exc
    return OpenAI(
        api_key=key,
        base_url=config.XAI_BASE_URL,
        timeout=120,
        max_retries=2,
    )


def _chat(client, user_prompt: str) -> str:
    from openai import APIConnectionError, APIStatusError, APITimeoutError, AuthenticationError, RateLimitError

    try:
        response = client.chat.completions.create(
            model=config.GROK_MODEL,
            temperature=0.3,
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
        )
    except AuthenticationError as exc:
        raise VideoSummaryError(
            "API 密钥无效，Grok 拒绝了请求。请打开 .env，检查 XAI_API_KEY 是否完整复制"
            "（一般以 xai- 开头），保存后再试。"
        ) from exc
    except RateLimitError as exc:
        raise VideoSummaryError(
            "Grok 暂时没法响应：可能是请求太频繁，也可能是账户余额不足。"
            "请到 https://console.x.ai 看一下余额，稍后再试。"
        ) from exc
    except APITimeoutError as exc:
        raise VideoSummaryError("等待 Grok 回复超时了。请检查网络后再试一次。") from exc
    except APIConnectionError as exc:
        raise VideoSummaryError("连接不上 xAI 的服务器（https://api.x.ai）。请检查网络后再试。") from exc
    except APIStatusError as exc:
        if exc.status_code in (400, 404):
            raise VideoSummaryError(
                f"当前配置的模型「{config.GROK_MODEL}」无法使用。"
                "请打开 config.py，把 GROK_MODEL 改成可用的模型（例如 grok-4.3），保存后再试。"
            ) from exc
        raise VideoSummaryError(f"Grok 接口返回了错误（HTTP {exc.status_code}）。可以稍后重试。") from exc

    try:
        content = response.choices[0].message.content
    except (AttributeError, IndexError) as exc:
        raise VideoSummaryError("Grok 的返回内容无法读取，请稍后重试。") from exc
    if content is None or not str(content).strip():
        raise VideoSummaryError("Grok 返回了空内容，请稍后重试。")
    return str(content).strip()


def _strip_fences(text: str) -> str:
    stripped = text.strip()
    if stripped.startswith("```"):
        stripped = re.sub(r"^```[a-zA-Z0-9]*\n?", "", stripped)
        stripped = re.sub(r"\n?```$", "", stripped)
    return stripped.strip()


def _say(on_status, message: str) -> None:
    if on_status is not None:
        on_status(message)
