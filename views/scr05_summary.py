from io import BytesIO
from zipfile import ZipFile
import streamlit as st
import pypdfium2 as pdfium
from views.navigation import current, go, link
from analysis.materials import MATERIAL_BUNDLE_NAME, render_page
from analysis.study import EMPHASIS, study_units


def source_ref(lecture,page):
    if "refs" in lecture:
        i,n = lecture["refs"][page-1]
        return lecture["files"][i], n, i
    return lecture["material"],page,0


def original(lecture,page):
    name, n, i = source_ref(lecture,page)
    if lecture.get("job_id") and "refs" in lecture:
        from storage.cloud_jobs import read_source
        from azure.core.exceptions import AzureError
        try:
            return read_source(lecture["job_id"],f"pages/{page}.png")
        except AzureError:
            return None
    raw = lecture.get("pdf_bytes")
    if not raw:
        return None
    if lecture["material"]==MATERIAL_BUNDLE_NAME:
        with ZipFile(BytesIO(raw)) as archive:
            raw = archive.read(str(i))
    try:
        return render_page(raw,n-1)
    except (pdfium.PdfiumError,ValueError,OSError):
        return None


def recording_label(lecture, index):
    label = f"녹취 문단 {index}"
    if lecture.get("recording_refs"):
        file_index, position = lecture["recording_refs"][index - 1]
        name = lecture["recording_files"][file_index]
        return f"{label} · 파일 {file_index + 1} {name} · 파일 내 문단 {position}"
    return label


@st.dialog("원본 슬라이드",width="large")
def enlarge(image, caption):
    st.image(image,caption=caption,width="stretch")


def summary():
    lecture = current()
    link("‹ 회차 목록","course")
    st.caption(lecture["course"])
    heading, tabs = st.columns([3,1])
    heading.title(lecture["session"])
    if tabs.button("키워드·강조"):
        go("keywords")
    units = study_units(lecture)
    with st.expander("전체 요약"):
        if lecture.get("lecture_summary"):
            st.write(lecture["lecture_summary"])
        else:
            for u in units:
                gen = lecture.get("generated",{}).get(str(u["page"]),{})
                st.write(gen.get("summary",u["summary"]))
    count = len(lecture["pages"])
    selected = min(max(1,st.session_state.get("slide_idx",1)),count)
    picker,prev,nxt,show = st.columns([3,1,1,2],vertical_alignment="bottom")
    page = picker.selectbox("슬라이드",range(1,count+1),index=selected-1,format_func=lambda n:f"{n} / {count}",
                            key=f"page_{st.session_state.lecture_id}_{selected}")
    if page!=selected:
        go("summary",slide_idx=page)
    if prev.button("‹ 이전",disabled=page==1):
        go("summary",slide_idx=page-1)
    if nxt.button("다음 ›",disabled=page==count):
        go("summary",slide_idx=page+1)
    name,n,_ = source_ref(lecture,page)
    is_pdf = name.lower().endswith(".pdf")
    visible = show.toggle("원본 표시",value=is_pdf,disabled=not is_pdf,key=f"show_original_{is_pdf}")
    right = st.container()
    if visible and is_pdf:
        left,right = st.columns([1,1.05],gap="medium")
        with left, st.container(border=True):
            st.subheader(f"원본 슬라이드 · {page}")
            image = original(lecture,page)
            caption = f"{name} · {n}쪽"
            if image:
                st.image(image,width="stretch")
                st.caption(caption)
                if st.button("크게 보기"):
                    enlarge(image,caption)
            else:
                st.caption("원본 이미지를 표시할 수 없어 추출된 텍스트로 대신합니다.")
                st.text(lecture["pages"][page-1])
    unit = next((u for u in units if u["page"]==page),None)
    with right:
        with st.container(border=True):
            st.subheader(f"교재 요약 · 슬라이드 {page}")
            st.write(lecture.get("generated",{}).get(str(page),{}).get("summary") or
                     (unit["summary"] if unit else "추출된 본문이 없습니다."))
            with st.expander("근거 보기"):
                st.caption(f"{name} · {n}쪽")
                st.text(lecture["pages"][page-1])
        with st.container(border=True):
            st.subheader("교수 설명 (녹음)")
            linked = unit["linked"] if unit else []
            if not linked:
                st.caption("이 슬라이드와 연결된 설명이 없습니다." if lecture["paragraphs"] else
                           "녹음 텍스트가 없어 교재 요약만 표시합니다.")
            else:
                explanation = lecture.get("recorded_explanations", {}).get(str(page))
                cited = set()
                if explanation:
                    st.write(explanation["text"])
                    cited = set(explanation["paragraphs"])
                with st.expander("녹취 원문 보기", expanded=not explanation):
                    for idx, body in linked:
                        suffix = " · 설명 근거" if idx in cited else ""
                        st.caption(recording_label(lecture, idx) + suffix)
                        if EMPHASIS.search(body):
                            st.warning("★ 강조 · "+body)
                        else:
                            st.text(body)
    with st.expander("슬라이드에 없는 보충 설명"):
        extras = [(i,t) for i,(t,m) in enumerate(zip(lecture["paragraphs"],lecture["matches"]),1) if m[0] is None]
        if not extras:
            st.caption("보충 설명이 없습니다.")
        for i,t in extras:
            st.caption(recording_label(lecture, i))
            st.text(t)
    if st.button("문제 만들기",type="primary"):
        go("setup",scope_terms=[])
