"""校对相关的程序检查单元测试（不调用 Grok）。"""

from summarize import (
    extract_transcript_timestamp_seconds,
    filter_timeline_by_transcript,
    normalize_timestamp,
)


def test_normalize_timestamp_formats():
    assert normalize_timestamp("0:00") == 0
    assert normalize_timestamp("00:00") == 0
    assert normalize_timestamp("[00:18]") == 18
    assert normalize_timestamp("1:02") == 62
    assert normalize_timestamp("01:02") == 62
    assert normalize_timestamp("1:02:03") == 3723
    assert normalize_timestamp("01:02:03") == 3723
    assert normalize_timestamp("bad") is None
    assert normalize_timestamp("61:00") is None


def test_extract_and_filter():
    transcript = "[00:00] hello\n[0:18] elephants\n[1:05] bye\n"
    assert extract_transcript_timestamp_seconds(transcript) == {0, 18, 65}

    summary = """## 整体总结
一段总结。

## 时间线
00:00 开场打招呼
00:18 提到大象
00:42 文字稿里没有的时间
1:05 结束道别
"""
    cleaned = filter_timeline_by_transcript(summary, transcript)
    assert "00:00 开场打招呼" in cleaned
    assert "00:18 提到大象" in cleaned
    assert "1:05 结束道别" in cleaned
    assert "00:42" not in cleaned


if __name__ == "__main__":
    test_normalize_timestamp_formats()
    test_extract_and_filter()
    print("ok")
