"""把字幕文件整理成带时间戳的文字稿。只处理文本，不访问网络。"""

from __future__ import annotations

import html
import json
import re

# 一行字幕开头的时间，例如 00:01:03.120 或 03:12.000
_TIME_RE = re.compile(
    r"(?:(\d{1,3}):)?(\d{1,2}):(\d{2})(?:[.,](\d{1,3}))?"
)

_LANG_NAMES = {
    "zh": "中文",
    "zh-hans": "简体中文",
    "zh-cn": "简体中文",
    "zh-hant": "繁体中文",
    "zh-tw": "繁体中文",
    "en": "英语",
    "ja": "日语",
    "ko": "韩语",
    "fr": "法语",
    "de": "德语",
    "es": "西班牙语",
    "ru": "俄语",
    "pt": "葡萄牙语",
}

_SKIP_LANGS = {"live_chat", "danmaku"}

_NOISE_EXACT = {
    "♪",
    "♫",
    "[music]",
    "[applause]",
    "[laughter]",
    "[noise]",
    "[音乐]",
    "[掌声]",
    "[笑声]",
    "（音乐）",
    "(music)",
    "(applause)",
}
_NOISE_INNER = re.compile(r"(music|applause|laughter|音乐|掌声|笑声)", re.I)
_FORMAT_ORDER = ("json3", "srv3", "vtt", "srt", "ttml", "srv1", "srv2")


def format_timestamp(seconds: float) -> str:
    """把秒数写成 03:12；超过 1 小时写成 1:03:12。"""
    total = max(0, int(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def lang_label(code: str | None) -> str:
    if not code:
        return "未知语言"
    key = code.lower().replace("_", "-")
    if key in _LANG_NAMES:
        return f"{_LANG_NAMES[key]} {code}"
    base = key.split("-")[0]
    if base in _LANG_NAMES:
        return f"{_LANG_NAMES[base]} {code}"
    return code


def render_transcript(segments: list[tuple[float, str]]) -> str:
    lines = [f"{format_timestamp(start)} {text}" for start, text in segments if text]
    return "\n".join(lines)


def choose_track(info: dict) -> tuple[str, bool, list] | None:
    """挑选一条字幕。返回 (语言代码, 是否自动字幕, 格式列表)。

    优先视频自带字幕，其次自动字幕。语言上优先原声，然后中文，然后英语。
    """
    original = str(info.get("language") or "")
    manual = _usable(info.get("subtitles") or {})
    auto = _usable(info.get("automatic_captions") or {})

    def is_original(lang: str) -> bool:
        if not original:
            return False
        left = lang.lower().replace("_", "-")
        right = original.lower().replace("_", "-")
        return left == right or left.startswith(right + "-") or right.startswith(left + "-")

    def is_zh(lang: str) -> bool:
        return lang.lower().replace("_", "-").startswith("zh")

    def is_en(lang: str) -> bool:
        lowered = lang.lower().replace("_", "-")
        return lowered == "en" or lowered.startswith("en-")

    for table, is_auto in ((manual, False), (auto, True)):
        for predicate in (is_original, is_zh, is_en):
            found = _first_match(table, predicate)
            if found is not None:
                lang, formats = found
                return lang, is_auto, formats

    for table, is_auto in ((manual, False), (auto, True)):
        if table:
            lang, formats = next(iter(table.items()))
            return lang, is_auto, formats
    return None


def choose_format(formats: list) -> dict | None:
    """在同一种语言的多种字幕格式里，优先选好解析的 json3，其次 vtt。"""
    usable = []
    for item in formats:
        if not isinstance(item, dict):
            continue
        if not item.get("url") and not item.get("data"):
            continue
        ext = str(item.get("ext") or "").lower()
        if ext in {"m3u8", "mhtml"}:
            continue
        usable.append(item)
    for ext in _FORMAT_ORDER:
        for item in usable:
            if str(item.get("ext") or "").lower() == ext:
                return item
    return usable[0] if usable else None


def parse_subtitle_bytes(raw: bytes) -> list[tuple[float, str]]:
    """识别 json / vtt / srt / xml 字幕，整理成 (开始秒数, 文字) 列表。"""
    if not raw or not raw.strip():
        return []
    text = raw.decode("utf-8", errors="replace").lstrip("\ufeff")
    stripped = text.lstrip()
    if not stripped:
        return []

    if stripped[0] in "{[":
        try:
            data = json.loads(stripped)
        except json.JSONDecodeError:
            data = None
        if data is not None:
            return _cleanup(parse_json_subs(data), rolling=False)

    if stripped.startswith("<"):
        xml_segments = parse_xml_subs(text)
        if xml_segments:
            return _cleanup(xml_segments, rolling=False)

    if stripped.startswith("WEBVTT") or "-->" in text:
        # 自动字幕的 vtt 经常是滚动字幕，同一句会越写越长，需要折叠。
        return _cleanup(parse_vtt(text), rolling=True)
    return []


def parse_json_subs(data: object) -> list[tuple[float, str]]:
    if isinstance(data, list):
        return parse_cue_list(data)
    if not isinstance(data, dict):
        return []
    events = data.get("events")
    if isinstance(events, list):
        return parse_json3(data)
    body = data.get("body")
    if isinstance(body, list):
        return parse_cue_list(body)
    for key in ("subtitles", "cues", "utterances", "data"):
        value = data.get(key)
        if isinstance(value, list):
            return parse_cue_list(value)
    return []


def parse_json3(data: dict) -> list[tuple[float, str]]:
    """YouTube 的 json3：每个 event 是一小段新词，不是整句重复。"""
    segments: list[tuple[float, str]] = []
    for event in data.get("events") or []:
        if not isinstance(event, dict):
            continue
        parts: list[str] = []
        for seg in event.get("segs") or []:
            if isinstance(seg, dict):
                parts.append(str(seg.get("utf8") or "").replace("\n", " "))
            elif isinstance(seg, str):
                parts.append(seg.replace("\n", " "))
        text = normalize_space("".join(parts))
        if not text:
            continue
        start = float(event.get("tStartMs") or 0) / 1000.0
        segments.append((start, text))
    return segments


def parse_cue_list(items: list) -> list[tuple[float, str]]:
    """B 站等网站常见的 {from, to, content} 列表。from 的单位是秒。"""
    segments: list[tuple[float, str]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        raw_text = item.get("content") or item.get("text") or item.get("line") or ""
        if not isinstance(raw_text, str):
            continue
        text = normalize_space(raw_text)
        if not text:
            continue
        start = _cue_start_seconds(item)
        if start is None:
            continue
        segments.append((start, text))
    return segments


def parse_vtt(text: str) -> list[tuple[float, str]]:
    lines = text.splitlines()
    segments: list[tuple[float, str]] = []
    index = 0
    while index < len(lines):
        stripped = lines[index].strip()
        if stripped.startswith(("NOTE", "STYLE", "REGION")):
            index += 1
            while index < len(lines) and lines[index].strip():
                index += 1
            continue
        if "-->" not in lines[index]:
            index += 1
            continue
        match = _TIME_RE.search(lines[index])
        if match is None:
            index += 1
            continue
        start = _match_to_seconds(match)
        index += 1
        buf: list[str] = []
        while index < len(lines) and lines[index].strip():
            if "-->" in lines[index]:
                break
            buf.append(lines[index])
            index += 1
        cue = normalize_space(" ".join(buf))
        if cue:
            segments.append((start, cue))
    return segments


def parse_xml_subs(text: str) -> list[tuple[float, str]]:
    segments: list[tuple[float, str]] = []
    for match in re.finditer(r"<p\b([^>]*)>(.*?)</p>", text, flags=re.I | re.S):
        attrs, body = match.group(1), match.group(2)
        start = _xml_start(attrs)
        if start is None:
            continue
        cue = normalize_space(re.sub(r"<[^>]+>", " ", body))
        if cue:
            segments.append((start, cue))
    return segments


def normalize_space(text: str) -> str:
    text = text.replace("\u200b", "").replace("\ufeff", "").replace("\xa0", " ")
    text = html.unescape(text)
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def finalize_segments(
    segments: list[tuple[float, str]],
    *,
    rolling: bool = False,
) -> list[tuple[float, str]]:
    """整理听写或字幕片段：去掉空行和噪声，并合并挨得很近的句子。"""
    return _cleanup(segments, rolling=rolling)


def _cleanup(segments: list[tuple[float, str]], *, rolling: bool) -> list[tuple[float, str]]:
    cleaned: list[tuple[float, str]] = []
    for start, text in segments:
        text = normalize_space(text)
        if not text or is_noise(text):
            continue
        cleaned.append((float(start), text))
    cleaned.sort(key=lambda item: item[0])
    if rolling:
        cleaned = _drop_rolling(cleaned)
    else:
        cleaned = _drop_exact_duplicates(cleaned)
    return _group_segments(cleaned)


def is_noise(text: str) -> bool:
    stripped = text.strip()
    if stripped.lower() in _NOISE_EXACT:
        return True
    bracket = re.fullmatch(r"[\[\(（【](.{0,40})[\]\)）】]", stripped)
    if bracket and _NOISE_INNER.search(bracket.group(1)):
        return True
    if re.fullmatch(r"[\W_]+", stripped, flags=re.UNICODE):
        return True
    return False


def _drop_exact_duplicates(segments: list[tuple[float, str]]) -> list[tuple[float, str]]:
    kept: list[tuple[float, str]] = []
    for start, text in segments:
        if kept and kept[-1][1] == text:
            continue
        kept.append((start, text))
    return kept


def _drop_rolling(segments: list[tuple[float, str]]) -> list[tuple[float, str]]:
    """自动字幕经常把同一句越写越长。保留变长后的那一句，去掉被包含的短句。"""
    collapsed: list[tuple[float, str]] = []
    for start, text in segments:
        if not collapsed:
            collapsed.append((start, text))
            continue
        prev_start, prev = collapsed[-1]
        if text == prev or prev.startswith(text):
            continue
        if text.startswith(prev):
            collapsed[-1] = (prev_start, text)
            continue
        collapsed.append((start, text))

    kept: list[tuple[float, str]] = []
    for index, (start, text) in enumerate(collapsed):
        if index + 1 < len(collapsed):
            nxt = collapsed[index + 1][1]
            if text in nxt and len(text) < len(nxt):
                continue
        kept.append((start, text))
    return kept


def _group_segments(
    segments: list[tuple[float, str]],
    max_gap: float = 1.5,
    max_span: float = 12.0,
    max_chars: int = 180,
) -> list[tuple[float, str]]:
    """把几乎连在一起的短词收成一行。中间停顿超过 1.5 秒就另起一行，好保住时间戳。"""
    if not segments:
        return []
    grouped: list[tuple[float, str]] = []
    start = segments[0][0]
    last_t = segments[0][0]
    parts = [segments[0][1]]
    for stamp, text in segments[1:]:
        prospective = join_parts(parts + [text])
        if stamp - last_t > max_gap or stamp - start > max_span or len(prospective) > max_chars:
            grouped.append((start, join_parts(parts)))
            start = stamp
            parts = [text]
        else:
            parts.append(text)
        last_t = stamp
    grouped.append((start, join_parts(parts)))
    return [(stamp, text) for stamp, text in grouped if text]


def join_parts(parts: list[str]) -> str:
    result = ""
    for part in parts:
        part = normalize_space(part)
        if not part:
            continue
        if not result:
            result = part
            continue
        if result.endswith(part):
            continue
        if part.startswith(result):
            result = part
            continue
        overlap = _suffix_prefix_overlap(result, part)
        if overlap >= 12:
            result = result + part[overlap:]
            continue
        if _needs_space(result, part):
            result = f"{result} {part}"
        else:
            result = f"{result}{part}"
    return normalize_space(result)


def _needs_space(left: str, right: str) -> bool:
    if not left or not right:
        return False
    if right[0] in ".,!?;:，。！？；：、)]}）】》%":
        return False
    if left[-1] in "([{\n（【《":
        return False
    if _is_cjk(left[-1]) or _is_cjk(right[0]):
        return False
    return True


def _is_cjk(ch: str) -> bool:
    code = ord(ch)
    return (
        0x4E00 <= code <= 0x9FFF
        or 0x3400 <= code <= 0x4DBF
        or 0x3000 <= code <= 0x303F
        or 0x3040 <= code <= 0x30FF
        or 0xFF00 <= code <= 0xFFEF
    )


def _suffix_prefix_overlap(left: str, right: str) -> int:
    max_n = min(len(left), len(right), 80)
    for size in range(max_n, 11, -1):
        if left.endswith(right[:size]):
            return size
    return 0


def _usable(table: dict) -> dict:
    cleaned = {}
    for lang, formats in table.items():
        if not formats or str(lang).lower() in _SKIP_LANGS:
            continue
        cleaned[str(lang)] = formats
    return cleaned


def _first_match(table: dict, predicate) -> tuple[str, list] | None:
    for lang in sorted(table):
        if predicate(lang):
            return lang, table[lang]
    return None


def _cue_start_seconds(item: dict) -> float | None:
    try:
        if "tStartMs" in item:
            return float(item["tStartMs"]) / 1000.0
        if "from" in item:
            return float(item["from"])
        if "start" in item:
            return float(item["start"])
        if "offset" in item:
            return float(item["offset"]) / 1000.0
    except (TypeError, ValueError):
        return None
    return None


def _xml_start(attrs: str) -> float | None:
    millis = re.search(r'\bt="(\d+)"', attrs)
    if millis:
        return int(millis.group(1)) / 1000.0
    begin = re.search(r'\bbegin="([^"]+)"', attrs)
    if not begin:
        return None
    value = begin.group(1).strip()
    if value.endswith("s") and value[:-1].replace(".", "", 1).isdigit():
        return float(value[:-1])
    match = _TIME_RE.search(value)
    if match is None:
        return None
    return _match_to_seconds(match)


def _match_to_seconds(match: re.Match) -> float:
    hours = int(match.group(1) or 0)
    minutes = int(match.group(2))
    seconds = int(match.group(3))
    frac = match.group(4)
    millis = 0
    if frac:
        if len(frac) == 1:
            millis = int(frac) * 100
        elif len(frac) == 2:
            millis = int(frac) * 10
        else:
            millis = int(frac[:3])
    return hours * 3600 + minutes * 60 + seconds + millis / 1000.0
