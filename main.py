"""命令行入口。

用法：
    python main.py "https://www.youtube.com/watch?v=..."
    python main.py "视频链接" --force-whisper
"""

from __future__ import annotations

import argparse
import sys

from errors import VideoSummaryError
from pipeline import run, save_markdown


def main(argv: list[str] | None = None) -> int:
    if sys.version_info < (3, 10):
        print("需要 Python 3.10 或更高版本。", file=sys.stderr)
        return 1

    parser = argparse.ArgumentParser(
        description="视频摘要小工具：读取字幕或听写声音，再用 Grok 生成中文摘要。",
    )
    parser.add_argument("url", help="视频链接，例如 https://www.youtube.com/watch?v=...")
    parser.add_argument(
        "--force-whisper",
        action="store_true",
        help="跳过字幕，直接把声音转写成文字（更慢，适合没有字幕或字幕很差的视频）",
    )
    parser.add_argument(
        "-o",
        "--output",
        help="摘要 Markdown 的保存路径。不填则存到项目里的 outputs 文件夹",
    )
    parser.add_argument(
        "--whisper-model",
        default=None,
        help="语音识别模型，例如 tiny、base、small。不填则使用 config.py 里的设置",
    )
    args = parser.parse_args(argv)

    def on_status(message: str) -> None:
        print(message, flush=True)

    try:
        result = run(
            args.url,
            force_whisper=args.force_whisper,
            whisper_model=args.whisper_model,
            on_status=on_status,
        )
    except VideoSummaryError as exc:
        transcript = getattr(exc, "transcript", None)
        if transcript is not None:
            print()
            _print_preview(transcript)
            print()
            sys.stdout.flush()
        print(f"出错了：{exc}", file=sys.stderr, flush=True)
        return 1
    except KeyboardInterrupt:
        print("\n已取消。", file=sys.stderr)
        return 130

    path = save_markdown(result.markdown, result.title, args.output)
    print()
    print(result.summary)
    print()
    if result.note:
        print(f"注意：{result.note}")
        print()
    print(f"已保存到：{path}")
    return 0


def _print_preview(transcript) -> None:
    print(f"视频标题：{transcript.title}")
    print(f"文字来源：{transcript.source}")
    print(f"文字稿字符数：{len(transcript.text)}")
    print("文字稿预览：")
    print(transcript.preview())


if __name__ == "__main__":
    raise SystemExit(main())
