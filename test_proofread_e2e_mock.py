"""用本地假 Grok 服务验证校对流程：会先编造「大象叫声」，校对后应删掉。"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import summarize

TRANSCRIPT = """00:01 Alright, so here we are, in front of the elephants.
00:04 The cool thing about these guys is that they have really,
00:09 really, really long trunks.
00:12 And that's cool.
00:17 And that's pretty much all there is to say.
"""

# 故意掺入字幕没有的「大象叫声」和一个伪造时间点。
HALLUCINATED = """## 整体总结
视频里有人站在大象前介绍长鼻子，伴随大象的叫声，最后匆匆收场。

## 时间线
00:01 站在大象前面开场
00:09 强调象鼻很长
00:14 伴随大象的叫声
00:17 表示没什么好说了
"""

PROOFREAD_OK = """## 整体总结
视频里有人站在大象前面，介绍这些大象有很长的鼻子，并说这很酷，最后表示差不多就这些。

## 时间线
00:01 站在大象前面开场
00:09 强调象鼻很长
00:17 表示没什么好说了
"""

_call_count = 0
_prompts: list[str] = []


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):  # noqa: A003
        return

    def do_POST(self):  # noqa: N802
        global _call_count
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        user = body["messages"][-1]["content"]
        _prompts.append(user)
        _call_count += 1
        # 第一次是生成摘要，第二次是校对。
        content = HALLUCINATED if "请根据下面的视频文字稿写一份中文摘要" in user else PROOFREAD_OK
        payload = {
            "choices": [{"message": {"role": "assistant", "content": content}}],
        }
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


def main() -> None:
    server = HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    summarize.config.XAI_BASE_URL = f"http://127.0.0.1:{port}/v1"
    summarize.config.GROK_MODEL = "mock-grok"
    # 走 _read_api_key 之外的路径：直接注入环境变量。
    import os

    os.environ["XAI_API_KEY"] = "xai-mock-key-for-test"

    summary, note = summarize.summarize_transcript("Me at the zoo", TRANSCRIPT, on_status=print)
    server.shutdown()

    assert note is None, note
    assert _call_count == 2, _call_count
    assert "校对" in _prompts[1] or "复核" in _prompts[1] or "待校对" in _prompts[1]
    assert "伴随大象的叫声" not in summary, summary
    assert "00:14" not in summary, summary
    # 时间线时间戳都必须能在文字稿里找到（统一格式后比较）。
    allowed = summarize.extract_transcript_timestamp_seconds(TRANSCRIPT)
    for line in summary.splitlines():
        match = summarize._TIMELINE_LINE_RE.match(line)
        if not match:
            continue
        seconds = summarize.normalize_timestamp(match.group(1))
        assert seconds in allowed, (line, seconds, allowed)
    print("---SUMMARY---")
    print(summary)
    print("mock e2e ok")


if __name__ == "__main__":
    main()
