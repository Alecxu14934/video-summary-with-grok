# 视频摘要小工具

把一个视频链接贴进来，这个工具会先去找字幕（包括网站自动生成的字幕）。找不到字幕时，它会把声音下载下来，听写成文字。然后把带时间戳的文字发给 Grok，生成一份中文摘要：先是 3 到 5 句话的整体总结，再是按时间排列的要点。生成后还会再对照文字稿校对一遍，并删掉文字稿里找不到的时间点，减少编造细节。结果可以在网页上看，也可以存成 Markdown 文件。

支持 YouTube、B 站，以及 [yt-dlp](https://github.com/yt-dlp/yt-dlp) 能打开的大部分公开视频。

## 你需要准备

- 一台 Mac
- 能上网
- 一个 xAI 账号，用来调用 Grok（要先充值，见下文）
- Python 3.10 或更高版本。打开「终端」，输入 `python3 --version` 回车，能看到 `Python 3.10` 或更高的数字就可以
- ffmpeg（用来处理声音）。终端里输入 `ffmpeg -version`，能看到版本号就说明已经装好了。没有的话，先安装 [Homebrew](https://brew.sh)，再运行：

```bash
brew install ffmpeg
```

## 1. 安装依赖

用 Cursor 打开这个项目文件夹，再打开终端（菜单 **Terminal → New Terminal**）。终端一般已经位于项目文件夹里。输入 `pwd` 回车，路径应以 `video-summary-with-grok` 结尾。

如果不是，可以输入 `cd `（cd 后面有一个空格），把项目文件夹拖进终端，再按回车。

然后把下面几行整段复制进去，按回车：

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```

看到行首出现 `(.venv)` 就说明虚拟环境已经打开。以后每次新开一个终端，都要先执行一次 `source .venv/bin/activate`，再运行工具。

如果项目里已经有 `.venv` 文件夹，可以跳过 `python3 -m venv .venv` 这一行，直接从 `source .venv/bin/activate` 开始。

安装时如果报错，多半是 Python 太新，语音识别组件还没有对应的安装包。可以改用 Python 3.12 再建一次虚拟环境（先关掉旧的）：

```bash
deactivate
rm -rf .venv
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```

## 2. 拿到 Grok 的 API 密钥

这一步只能你自己做，工具没法代劳。

1. 打开 https://console.x.ai ，登录。
2. 充值 **5 美元**（最低充值金额，预付费，没用完会留在账户里接着用）。
   充值页面默认可能开着「自动充值」。请把它关掉，或者设一个你能接受的每月上限。
3. 在页面里创建一个 API Key。它是一串以 `xai-` 开头的字符，创建时通常只完整显示一次，请立刻复制。
4. 回到项目文件夹，用文本编辑器打开 `.env` 文件（已经建好，里面有一行 `XAI_API_KEY=`）。
5. 把密钥粘贴到等号后面，不要加引号，不要有空格。保存。例如：

```text
XAI_API_KEY=xai-这里换成你复制的密钥
```

`.env` 里是密钥，不要发给别人，也不要上传到 GitHub。仓库已经忽略这个文件。可以对照 `.env.example` 看应该写成什么样。

## 3. 运行网页版

虚拟环境处于打开状态时，运行：

```bash
streamlit run app.py
```

浏览器会打开一个页面。把视频链接贴进输入框，点 **生成摘要**。摘要出现后，可以点 **下载为 Markdown** 保存到电脑。

浏览器没有自动打开时，看终端里的 `Local URL`，一般是 http://localhost:8501 ，用浏览器打开这个地址。

用完后回到终端，按 `Ctrl + C` 停止。

## 4. 运行命令行版

虚拟环境处于打开状态时：

```bash
python main.py "https://www.youtube.com/watch?v=jNQXAC9IVRw"
```

把引号里的地址换成你要看的视频。终端会打印中文摘要，并在项目的 `outputs` 文件夹里保存一个 `.md` 文件。

想自己指定保存位置：

```bash
python main.py "视频链接" -o 我的摘要.md
```

字幕缺失，或者字幕明显不对时，可以跳过字幕、直接听写声音（更慢）：

```bash
python main.py "视频链接" --force-whisper
```

## 摘要长什么样

文件里大致是这样：

```markdown
# 视频标题

- 链接：<https://...>
- 文字来源：自动生成的字幕（英语 en）

## 整体总结
这里是 3 到 5 句话，说明整支视频在讲什么。

## 时间线
00:15 开场介绍了今天要做的事
03:12 解释了为什么这一步不能跳过
```

## 想换模型

用文本编辑器打开 `config.py`，找到这一行：

```python
GROK_MODEL = "grok-4.3"
```

默认是较便宜的 `grok-4.3`。想要更强的效果，把引号里的名字改成 `grok-4.7`，保存后再运行。不用改其他代码。

语音听写的模型在同一个文件的 `WHISPER_MODEL`。`tiny` 更快，`small` 更准，默认是 `base`。

## 常见问题

### 提示还没有填写 API 密钥

`.env` 里的 `XAI_API_KEY=` 后面是空的，或者终端没有加载到它。打开 `.env` 把密钥贴上并保存，然后重新运行。不要把密钥写成 `XAI_API_KEY = 密钥`（等号两边不要空格）。

### 提示密钥无效，或余额不足

到 https://console.x.ai 确认密钥没有被删掉，账户里还有余额。密钥一般以 `xai-` 开头，复制时不要多带空格或换行。

### 提示当前模型无法使用

打开 `config.py`，把 `GROK_MODEL` 改成账户能用的模型名，例如 `grok-4.3`。

### 视频没有字幕会怎样

工具会自动改为下载声音，再用语音识别听写成文字，然后照常生成摘要。听写比读字幕慢。第一次听写还会下载识别模型（大约一百多 MB），需要保持联网。

网页上也可以勾选「跳过字幕，直接听写声音」。命令行加上 `--force-whisper` 是同一件事。

### 提示没有找到 ffmpeg

声音处理需要 ffmpeg。Mac 上在终端运行：

```bash
brew install ffmpeg
```

装在用户目录（例如 `~/.local/bin`）里的 ffmpeg，工具也会去找。装好后重新打开终端，再运行本工具。

### 链接打不开、视频是私密的、或网站拒绝访问

请确认：

- 链接以 `http://` 或 `https://` 开头，是某一个视频的页面，不是整个频道或播放列表
- 视频是公开的，不需要登录才能看
- 网络可以打开这个网站

可以换一条短的公开视频再试，例如：

```text
https://www.youtube.com/watch?v=jNQXAC9IVRw
```

### 摘要只有前面一部分

视频很长时，文字稿会按段交给 Grok；超过上限的后半段不会送去总结，结果里会有一句「注意」说明这一点。可以换一段较短的视频，或只总结你关心的那一集。

### 终端提示 `command not found` 或 `ModuleNotFoundError`

多半是虚拟环境没打开，或依赖没装完。在项目文件夹里重新执行：

```bash
source .venv/bin/activate
pip install -r requirements.txt
```

行首要能看到 `(.venv)`。

### 第一次运行特别慢、好像卡住了

听写声音时，第一次要下载语音模型，后面会快很多。请等终端里出现新的进度文字，不要马上关掉。

## 文件分别是做什么的

| 文件 | 作用 |
| --- | --- |
| `app.py` | 网页版 |
| `main.py` | 命令行版 |
| `config.py` | 模型名字等可以改的设置 |
| `.env` | 你的 API 密钥（自己填，不要外传） |
| `requirements.txt` | 需要安装的 Python 库 |

其余 `.py` 文件是内部步骤（下载字幕、听写、调用 Grok），一般不用打开。
