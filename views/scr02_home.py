import streamlit as st
from storage import library_db as db
from storage import workspace_db as records
from views.navigation import active_jobs, go, link, user
from views.study_ui import confirm_delete


@st.dialog("과목 추가")
def add_course():
    with st.form("new_course"):
        name = st.text_input("과목명", max_chars=30)
        if st.form_submit_button("저장", type="primary"):
            try:
                records.add_course(user(),name)
            except ValueError as exc:
                st.error(str(exc))
            else:
                go("home", notice="과목을 추가했습니다.")


def home():
    title, action = st.columns([4,1])
    title.title("내 과목")
    if action.button("＋ 과목 추가",type="primary"):
        add_course()
    names = records.courses(user())
    items, history = records.lectures(user()), db.history(user())
    if not names:
        st.info("아직 과목이 없습니다. 과목을 추가해 첫 회차를 등록하세요.")
    jobs = active_jobs()
    for start in range(0,len(names),3):
        for col, name in zip(st.columns(3),names[start:start+3]):
            rows = [r for r in history if r["course"] == name][:20]
            count = sum(r["course"]==name for r in [*items,*jobs])
            with col, st.container(border=True):
                st.subheader(name)
                st.caption(f"회차 {count}개")
                st.metric("최근 정답률", f"{sum(r['score']==1 for r in rows)/len(rows):.0%}" if rows else "—")
                left,right = st.columns(2)
                if left.button("과목 열기", key=f"open_{name}"):
                    go("course", course=name)
                if right.button("삭제", key=f"del_{name}"):
                    confirm_delete("과목",name)
    for run in records.recent_runs(user()):
        done = run["status"] == "done"
        with st.container(horizontal=True):
            st.caption(f"{run['session']} · {run['created']}")
            link("채점 결과 보기" if done else "이어서 풀기", "result" if done else "solve",
                 key=f"resume_{run['id']}",run_id=run["id"])
