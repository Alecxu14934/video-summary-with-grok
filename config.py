"""项目配置。

最常改的是 GROK_MODEL。默认用较便宜的 grok-4.3；想要更强的效果，
可以改成 grok-4.7。改完保存即可，不用动其他文件。
"""

from __future__ import annotations

from pathlib import Path

# 项目根目录（本文件所在的文件夹）
ROOT = Path(__file__).resolve().parent

# Grok 模型名称。默认 grok-4.3（便宜）；想要更强可改成 grok-4.7。
GROK_MODEL = "grok-4.3"

# xAI 的 OpenAI 兼容接口地址
XAI_BASE_URL = "https://api.x.ai/v1"

# 语音识别模型。可选 tiny、base、small、medium、large-v3。
# 越小越快，越大越准。base 适合大多数视频。
# 请用多语言模型（不要用 tiny.en 这种只懂英语的），中文视频才听得准。
WHISPER_MODEL = "base"

# 在 Mac 上用 CPU 即可，不依赖独立显卡。
WHISPER_DEVICE = "cpu"
WHISPER_COMPUTE_TYPE = "int8"

# 一次发给 Grok 的文字稿大约不超过这么多个字符。
# 更长的稿子会分段摘要，再合并成一份。
CHUNK_CHARS = 12000

# 最多分这么多段。再长的部分会丢掉，并在摘要里注明。
MAX_CHUNKS = 8
