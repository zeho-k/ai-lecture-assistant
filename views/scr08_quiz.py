import streamlit as st
from storage import workspace_db as records
from views.navigation import go, user
from views.study_ui import active_quiz, evaluate


def submit_quiz(run,body):
    with st.spinner("답안을 채점하는 중입니다."):
        body["results"] = [evaluate(q,body["answers"].get(str(i),"")) for i,q in enumerate(body["questions"])]
        records.finish(user(),run,body)
    go("result")


@st.dialog("미응답 문항 확인")
def confirm_submit(run,body,missing):
    st.write("미응답 문항 · "+", ".join(map(str,missing)))
    st.caption("비어 있는 문항은 오답으로 처리됩니다.")
    left,right = st.columns(2)
    if left.button("계속 풀기"):
        st.rerun(scope="app")
    if right.button("그대로 제출",type="primary"):
        submit_quiz(run,body)


def solve():
    run,body,status = active_quiz()
    if status=="done":
        go("result")
    questions = body["questions"]
    idx = body["index"]
    q = questions[idx]
    st.title("문제 풀이")
    st.progress((idx+1)/len(questions),text=f"{idx+1} / {len(questions)}")
    with st.container(border=True):
        st.caption(f"Q{idx+1} · {q['kind']}")
        st.subheader(q["prompt"])
        old = body["answers"].get(str(idx))
        key = f"response_{run}_{idx}"
        if q["kind"]=="객관식":
            answer = st.radio("답안",q["options"],index=q["options"].index(old) if old in q["options"] else None,key=key)
        else:
            widget = st.text_area if q["kind"]=="서술형" else st.text_input
            answer = widget("내 답안",value=old or "",key=key)
    if answer!=old:
        body["answers"][str(idx)] = answer
        records.save_draft(user(),run,body)
    with st.container(horizontal=True):
        back = st.button("이전",disabled=idx==0)
        forward = st.button("다음",disabled=idx==len(questions)-1)
        submit = st.button("제출",type="primary")
    if back or forward:
        body["index"] += 1 if forward else -1
        records.save_draft(user(),run,body)
        st.rerun()
    if submit:
        missing = [i+1 for i in range(len(questions)) if not (body["answers"].get(str(i)) or "").strip()]
        if missing:
            confirm_submit(run,body,missing)
        else:
            submit_quiz(run,body)
    st.caption("정답과 근거는 제출 후에 공개됩니다.")
