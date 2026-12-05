import streamlit as st
from storage import library_db as db
from storage import workspace_db as records
from views.navigation import go, user
from views.study_ui import evidence, practice_link


def wrong_notes():
    st.title("오답 노트")
    all_rows = [r for r in db.history(user()) if r["score"]<1]
    preset = st.session_state.get("review_filter",{})
    a,b = st.columns(2)
    courses = ["전체",*records.courses(user())]
    course = a.selectbox("과목",courses,index=courses.index(preset["course"]) if preset.get("course") in courses else 0)
    rows = [r for r in all_rows if course=="전체" or r["course"]==course]
    session = b.selectbox("회차",["전체",*sorted({r["session"] for r in rows})])
    status = st.radio("복습 상태",["전체","미복습","복습 완료"],index=1 if preset.get("topic") else 0,horizontal=True)
    if preset.get("topic"):
        st.caption("단원 · "+preset["topic"])
        if st.button("단원 필터 해제"):
            go("wrong",review_filter={})
    rows = [r for r in rows if (session=="전체" or r["session"]==session)
            and (not preset.get("topic") or r["question"]["topic"]==preset["topic"])]
    st.caption(f"오답 {len(rows)}개 · 미복습 {sum(not r['reviewed'] for r in rows)}개")
    selected,unreviewed = [],[]
    for r in rows:
        if status!="전체" and bool(r["reviewed"])!=(status=="복습 완료"):
            continue
        q = r["question"] | {"lecture":r["lecture"]}
        if not r["reviewed"]:
            unreviewed.append(q)
        with st.expander(f"{r['session']} · {q['kind']} · {q['prompt'][:55]} · #{r['id']}"):
            st.write(q["prompt"])
            st.text(f"내 답 · {r['answer'] or '미응답'}\n정답 · {q['answer']}")
            st.write(q.get("explanation",r["feedback"]))
            evidence(q,str(r["id"]))
            completed = st.checkbox("복습 완료",value=bool(r["reviewed"]),key=f"review_{r['id']}")
            if completed!=bool(r["reviewed"]):
                records.review(user(),r["id"],completed)
                st.rerun()
            if st.checkbox("다시 풀기 선택",key=f"pick_{r['id']}"):
                selected.append(q)
    if not rows:
        st.info("아직 오답이 없습니다." if not all_rows else "조건에 맞는 오답이 없습니다.")
        practice_link()
    elif st.button("선택한 오답 다시 풀기",disabled=not(selected or unreviewed)):
        go("solve",run_id=records.new_quiz(user(),selected or unreviewed,count_usage=False))
