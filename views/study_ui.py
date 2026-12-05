import streamlit as st
from storage import library_db as db
from storage import workspace_db as records
from views.navigation import go, logout, open_lecture, user
from analysis.study import grade


KINDS = ["객관식","단답형","서술형"]


def active_quiz():
    run = st.session_state.get("run_id")
    body,status = records.quiz_run(user(),run)
    if not body:
        go("home",notice="홈에서 풀던 문제를 선택하거나 새 문제를 만들어 주세요.")
    return run,body,status


def evaluate(q, answer):
    if not answer or not answer.strip():
        return {"score":0.,"feedback":"미응답으로 제출했습니다."}
    try:
        from analysis.local_jobs import matcher
        score,feedback = grade(q,answer,matcher)
        return {"score":score,"feedback":feedback}
    except (ValueError,FileNotFoundError):
        return {"score":None,"feedback":"채점을 완료하지 못했습니다. 다시 채점해 주세요."}


def evidence(q, key):
    with st.expander("근거 보기"):
        st.write(f"슬라이드 {q['page']}")
        if q.get("paragraph_ids"):
            st.caption("연결된 녹음 문단 "+", ".join(map(str,q["paragraph_ids"])))
        st.text(q["source"])
        if st.button("슬라이드로 이동",key="evidence_"+key):
            open_lecture(q["lecture"],page=q["page"])


def practice_link():
    if st.button("문제 만들기",type="primary"):
        if st.session_state.get("preview"):
            go("setup",scope_terms=[])
        go("home",notice="과목을 열고 회차의 문제 만들기를 선택하세요.")


@st.dialog("삭제 확인")
def confirm_delete(kind, identity=None, label=""):
    name = label or str(identity or kind)
    st.write(f"{name} · 삭제하면 자료와 관련 학습 기록을 복구할 수 없습니다.")
    password = st.text_input("비밀번호 다시 입력",type="password") if kind=="회원 탈퇴" else ""
    cancel,confirm = st.columns(2)
    if cancel.button("취소"):
        st.rerun(scope="app")
    if confirm.button("삭제",type="primary"):
        try:
            if kind=="회원 탈퇴":
                db.authenticate(st.session_state.username,password)
                records.remove_data(user(),account=True)
                logout()
            elif kind=="과목":
                records.remove_data(user(),identity)
            elif kind=="전체 자료":
                records.remove_data(user())
            elif kind=="작업":
                if db.postgres_enabled():
                    from storage.cloud_jobs import delete_cloud_lecture
                    delete_cloud_lecture(user(),job_id=identity)
                else:
                    from analysis.local_jobs import delete_job
                    delete_job(user(),identity)
            else:
                db.delete_lecture(user(),identity)
        except ValueError as exc:
            st.error(str(exc))
            return
        except Exception:
            st.error(f"{name} 삭제에 실패했습니다. 다시 시도해 주세요.")
            return
        st.session_state.pop("preview",None)
        go("home" if kind=="과목" else st.session_state.get("current_view","settings"),notice="삭제했습니다.")
