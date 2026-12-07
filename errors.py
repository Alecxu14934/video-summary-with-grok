"""给人看的中文错误。程序里遇到问题都抛这个，而不是一长串英文报错。"""

from __future__ import annotations


class VideoSummaryError(Exception):
    """展示给使用者的说明。transcript 在「文字已经拿到、但摘要失败」时带上。"""

    def __init__(self, message: str, transcript: object | None = None):
        super().__init__(message)
        self.transcript = transcript
