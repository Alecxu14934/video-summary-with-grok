"""用「Me at the zoo」公开字幕实测 Grok 摘要 + 校对（需要 XAI_API_KEY）。"""

from __future__ import annotations

import os
import re
import sys

from summarize import (
    _TIMELINE_LINE_RE,
    api_key_configured,
    extract_transcript_timestamp_seconds,
    normalize_timestamp,
    summarize_transcript,
)

# 来自 Wikimedia 公开英文字幕（TimedText:Me_at_the_zoo.webm.en.srt），与原片内容一致。
TITLE = "Me at the zoo"
URL = "https://www.youtube.com/watch?v=jNQXAC9IVRw"
TRANSCRIPT = """00:01 Alright, so here we are, in front of the elephants.
00:04 The cool thing about these guys is that they have really,
00:09 really, really long trunks.
00:12 And that's cool.
00:17 And that's pretty much all there is to say.
"""

# 字幕里没有出现、若被编造就应判定失败的内容。
FORBIDDEN = [
    "大象的叫声",
    "大象叫声",
    "吼叫",
    "咆哮",
    "baaaaa",
    "音乐响起",
]


def main() -> int:
    if not api_key_configured():
        print("缺少 XAI_API_KEY，无法调用真实 Grok。请在安全表单里填写后再测。", file=sys.stderr)
        return 2

    summary, note = summarize_transcript(TITLE, TRANSCRIPT, on_status=print)
    print()
    print("===== 摘要 =====")
    print(summary)
    if note:
        print()
        print("注意：", note)

    for bad in FORBIDDEN:
        if bad.lower() in summary.lower():
            print(f"失败：摘要里出现了字幕没有的内容：{bad}", file=sys.stderr)
            return 1

    allowed = extract_transcript_timestamp_seconds(TRANSCRIPT)
    missing = []
    timeline_rows = 0
    in_timeline = False
    for line in summary.splitlines():
        if line.strip().startswith("## ") and "时间线" in line:
            in_timeline = True
            continue
        if line.strip().startswith("## "):
            in_timeline = False
            continue
        if not in_timeline:
            continue
        match = _TIMELINE_LINE_RE.match(line)
        if match is None:
            continue
        timeline_rows += 1
        seconds = normalize_timestamp(match.group(1))
        if seconds is None or seconds not in allowed:
            missing.append(line.strip())

    if timeline_rows == 0:
        print("失败：没有解析到时间线条目。", file=sys.stderr)
        return 1
    if missing:
        print("失败：下列时间戳在文字稿里找不到：", file=sys.stderr)
        for row in missing:
            print(" ", row, file=sys.stderr)
        return 1

    print()
    print(f"通过：无编造内容；时间线 {timeline_rows} 条时间戳均能在文字稿中找到。")
    print(f"参考视频：{URL}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
