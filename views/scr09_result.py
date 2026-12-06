import streamlit as st
from storage import workspace_db as records
from views.navigation import go, link, open_lecture, user
from views.study_ui import active_quiz, evaluate, evidence, KINDS


def results():
    run,body,status = active_quiz()
    if status!="done":
        go("solve")
    questions = body["questions"]
    rows = list(zip(questions,body["results"]))
    graded = [r for _,r in rows if r["score"] is not None]
    correct = sum(r["score"]==1 for r in graded)
    pending = len(rows) - len(graded)
    st.title("채점 결과")
    st.metric("점수",f"{correct} / {len(graded)}",help="채점 완료 문항 중 만점을 받은 문항 수")
    st.caption(f"정답률 {correct/len(graded):.0%}" if graded else "채점 대기 중")
    for col,kind in zip(st.columns(3),KINDS):
        scores = [r["score"] for q,r in rows if q["kind"]==kind and r["score"] is not None]
        col.metric(kind,f"{scores.count(1)} / {len(scores)}")
    wrong = len(graded)-correct
    st.caption(f"오답 {wrong}개가 오답 노트에 저장되었습니다.")
    if pending:
        st.warning(f"답안은 저장됐습니다. 채점 보류 문항 {pending}개는 각 문항에서 다시 채점할 수 있습니다.")
    only_wrong = st.radio("보기",["전체","오답만"],horizontal=True)=="오답만"
    if only_wrong and not wrong:
        st.info("틀린 문항이 없습니다.")
    for i,(q,r) in enumerate(rows):
        score = r["score"]
        if only_wrong and score in (1,None):
            continue
        label = "채점 보류" if score is None else "정답" if score==1 else "오답"
        with st.expander(f"Q{i+1} · {label} · {q['kind']}"):
            st.write(q["prompt"])
            st.write("내 답 · "+(body["answers"].get(str(i)) or "미응답"))
            st.write("정답 · "+q["answer"])
            st.write(q.get("explanation",q["source"]))
            st.info(r["feedback"])
            evidence(q,f"{run}_{i}")
            if score is None and st.button("다시 채점",key=f"regrade_{i}"):
                body["results"][i] = evaluate(q,body["answers"].get(str(i),""))
                records.finish(user(),run,body,retry_index=i)
                st.rerun()
    with st.container(horizontal=True):
        link("오답 노트 보기","wrong",review_filter={})
        if st.button("새 문제 만들기"):
            open_lecture(questions[0]["lecture"],"setup")
