"""网页入口。在项目文件夹里运行：streamlit run app.py"""

from __future__ import annotations

import streamlit as st

from errors import VideoSummaryError
from pipeline import run, safe_stem

st.set_page_config(page_title="视频摘要小工具", layout="centered")
st.title("视频摘要小工具")
st.write(
    "把 YouTube、B 站或其他视频链接粘贴到下面，点「生成摘要」。"
    "工具会先找字幕；没有字幕就听写声音，然后用 Grok 写成中文摘要。"
)

with st.form("summarize"):
    url = st.text_input(
        "视频链接",
        placeholder="https://www.youtube.com/watch?v=jNQXAC9IVRw",
    )
    force_whisper = st.checkbox(
        "跳过字幕，直接听写声音（更慢，适合没有字幕或字幕质量很差的视频）"
    )
    submitted = st.form_submit_button("生成摘要", type="primary")

if submitted:
    st.session_state.pop("result", None)
    st.session_state.pop("error", None)
    st.session_state.pop("error_transcript", None)
    st.session_state.pop("error_source", None)
    if not url.strip():
        st.session_state["error"] = "请先粘贴视频链接。"
    else:
        with st.status("正在处理…", expanded=True) as box:

            def on_status(message: str) -> None:
                box.write(message)

            try:
                result = run(url, force_whisper=force_whisper, on_status=on_status)
            except VideoSummaryError as exc:
                box.update(label="没有完成", state="error", expanded=True)
                st.session_state["error"] = str(exc)
                transcript = getattr(exc, "transcript", None)
                if transcript is not None:
                    st.session_state["error_transcript"] = transcript.text
                    st.session_state["error_source"] = transcript.source
            else:
                box.update(label="摘要生成好了", state="complete", expanded=False)
                st.session_state["result"] = result

error = st.session_state.get("error")
if error:
    st.error(error)

error_transcript = st.session_state.get("error_transcript")
if error_transcript:
    source = st.session_state.get("error_source") or ""
    with st.expander("已经拿到的文字稿"):
        if source:
            st.caption(f"文字来源：{source}")
        st.text(error_transcript)

result = st.session_state.get("result")
if result is not None:
    st.divider()
    # Markdown 会把单个换行并成一行，行尾加两个空格才能让时间线逐行显示。
    st.markdown(result.markdown.replace("\n", "  \n"))
    st.download_button(
        label="下载为 Markdown",
        data=result.markdown.encode("utf-8"),
        file_name=f"{safe_stem(result.title)}.md",
        mime="text/markdown",
    )
    with st.expander("查看文字稿"):
        st.caption(f"文字来源：{result.source}")
        st.text(result.transcript)
elif not error:
    st.info("摘要会显示在这里。")
