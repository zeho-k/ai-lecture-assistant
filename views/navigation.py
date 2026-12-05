import streamlit as st

from storage import library_db as db


def go(screen, **context):
    st.session_state.update(context)
    st.session_state.destination = screen
    st.rerun(scope="app")


def link(label, screen, *, key=None, **context):
    if st.button(label, key=key):
        go(screen, **context)


def logout():
    st.session_state.clear()
    st.rerun()


def user():
    return st.session_state.user_id


def open_lecture(lecture_id, screen="summary", page=1):
    lecture = db.load_lecture(user(), lecture_id)
    if not lecture:
        go("home", notice="회차가 삭제되었습니다. 다른 회차를 선택해 주세요.")
    st.session_state.pop("scope_terms", None)
    go(screen, lecture_id=lecture_id, preview=lecture, course=lecture["course"], slide_idx=page)


def current():
    preview = st.session_state.get("preview")
    if not preview:
        go("home", notice="먼저 과목과 완료된 회차를 선택해 주세요.")
    return preview


def active_jobs():
    if db.postgres_enabled():
        from storage.cloud_jobs import pending_jobs
        return pending_jobs(user())
    from analysis.local_jobs import pending_jobs
    return pending_jobs(user())
