import streamlit as st
from storage import library_db as db
from storage import workspace_db as records
from views.navigation import active_jobs, go, link, open_lecture, user
from views.study_ui import confirm_delete


def course():
    name = st.session_state.get("course")
    if name not in records.courses(user()):
        go("home")
    link("‹ 홈","home")
    left,right = st.columns([4,1])
    left.title(name)
    if right.button("＋ 회차 추가",type="primary"):
        go("upload")
    ongoing = any(j["course"]==name and j["status"] in ("queued","working") for j in active_jobs())

    @st.fragment(run_every=4 if ongoing else None)
    def listing():
        jobs = [j for j in active_jobs() if j["course"]==name]
        if ongoing and not any(j["status"] in ("queued","working") for j in jobs):
            st.rerun(scope="app")
        rows = [r for r in records.lectures(user()) if r["course"]==name]
        if not jobs and not rows:
            st.info("아직 회차가 없습니다. 회차 추가에서 교재를 등록하세요.")
        for item in [*jobs,*rows]:
            status = item.get("status","done")
            label,color = {"done":("완료","green"),"working":("처리 중","blue"),"queued":("대기","gray"),
                           "failed":("실패","red"),"uploading":("대기","gray")}[status]
            with st.container(border=True):
                c1,c2,c3 = st.columns([3,2,1])
                c1.subheader(item["session"])
                created = str(item.get("created_at") or item.get("created") or "")[:10]
                c1.caption(created)
                files = item.get("file_count") or item.get("files") or 1
                has_notes = item.get("has_notes",bool(item.get("transcript")))
                c2.write(f"교재 {files}개 · 녹음 {'있음' if has_notes else '없음'}")
                c3.badge(label,color=color)
                identity = f"{status}_{item['id']}"
                with st.container(horizontal=True):
                    if st.button("요약 보기",key="s"+identity,disabled=status!="done"):
                        open_lecture(item["id"])
                    if st.button("문제 만들기",key="q"+identity,disabled=status!="done"):
                        open_lecture(item["id"],"setup")
                    if status=="failed" and st.button("재처리",key="r"+identity):
                        if db.postgres_enabled():
                            from storage.cloud_jobs import retry
                        else:
                            from analysis.local_jobs import retry
                        retry(user(),item["id"])
                        go("course")
                    if st.button("삭제",key="d"+identity):
                        confirm_delete("회차" if status=="done" else "작업",item["id"],item["session"])
                if status=="failed":
                    st.error(item.get("error_message") or "분석에 실패했습니다. 재처리를 눌러 주세요.")
    listing()
