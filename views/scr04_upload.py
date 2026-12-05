import streamlit as st
from storage import library_db as db
from storage import workspace_db as records
from analysis.materials import collect_transcript, pack_materials, pack_transcripts
from views.navigation import go, link, user


def upload():
    course = st.session_state.get("course")
    if course not in records.courses(user()):
        go("home")
    link("‹ 과목 상세","course")
    st.title("자료 업로드")
    st.caption(course)
    with st.form("materials"):
        title = st.text_input("회차 제목",max_chars=50)
        books = st.file_uploader("교재 파일 (PPTX·PDF)",type=["pdf","pptx"],accept_multiple_files=True,
                                 max_upload_size=50)
        notes = st.file_uploader("녹음 텍스트 (.txt, 선택)",type=["txt"],accept_multiple_files=True,max_upload_size=5)
        st.caption("교재는 파일당 50MB, 녹음 텍스트는 파일당 5MB까지 올릴 수 있습니다. 녹취를 수업 순서대로 추가해 주세요.")
        st.info("자료와 녹음은 본인에게만 보입니다. 녹음은 개인 학습 목적으로 사용해 주세요. "
                "PPTX를 PDF로 내보내서 올리면 원본 슬라이드도 함께 볼 수 있습니다.")
        submitted = st.form_submit_button("분석 시작",type="primary")
    if not submitted:
        return
    try:
        if not title.strip():
            raise ValueError("회차 제목을 입력해 주세요.")
        if not books:
            raise ValueError("교재 파일을 1개 이상 올려 주세요.")
        for f in books:
            if not f.name.lower().endswith((".pdf",".pptx")) or f.size>50*1024**2:
                raise ValueError(f"{f.name} · 50MB 이하의 PPTX 또는 PDF를 선택해 주세요.")
        for note in notes:
            if not note.name.lower().endswith(".txt") or note.size>5*1024**2:
                raise ValueError(f"{note.name} · 5MB 이하의 TXT 파일을 선택해 주세요.")
        transcript_name, transcript = pack_transcripts([(note.name, note.getvalue()) for note in notes])
        collect_transcript(transcript_name, transcript)
        if db.postgres_enabled():
            from storage.cloud_jobs import submit
        else:
            from analysis.local_jobs import submit
        with st.spinner("자료를 등록하는 중입니다."):
            name, raw = pack_materials([(f.name,f.getvalue()) for f in books])
            existing = submit(user(),course,title.strip(),name,transcript_name,raw,transcript,len(books))
    except ValueError as exc:
        st.error(str(exc))
    except Exception:
        st.error("업로드에 실패했습니다. 저장소 연결을 확인하고 다시 시도해 주세요.")
    else:
        go("course",notice="이미 분석한 자료입니다." if existing else "자료를 등록했습니다. 분석 상태를 확인하세요.")
