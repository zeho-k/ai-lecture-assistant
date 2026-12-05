import streamlit as st
from storage import workspace_db as records
from views.navigation import logout, user
from views.study_ui import confirm_delete


def settings():
    st.title("설정")
    st.subheader("계정")
    st.text_input("아이디",value=st.session_state.username,disabled=True)
    with st.expander("비밀번호 변경"), st.form("change_pw",clear_on_submit=True):
        old = st.text_input("현재 비밀번호",type="password")
        new = st.text_input("새 비밀번호",type="password")
        if st.form_submit_button("변경"):
            try:
                records.change_password(user(),old,new)
                st.success("비밀번호를 변경했습니다.")
            except ValueError as exc:
                st.error(str(exc))
    st.subheader("데이터 관리")
    rows = records.lectures(user())
    if not rows:
        st.caption("업로드한 자료가 없습니다.")
    for r in rows:
        with st.container(horizontal=True):
            st.write(f"{r['course']} · {r['session']}")
            if r["bytes"]:
                st.caption(f"{r['bytes']/1024**2:.2f} MB")
            if st.button("삭제",key=f"remove{r['id']}"):
                confirm_delete("회차",r["id"],r["session"])
    if st.button("전체 자료 삭제"):
        confirm_delete("전체 자료")
    st.divider()
    if st.button("로그아웃"):
        logout()
    if st.button("회원 탈퇴"):
        confirm_delete("회원 탈퇴")
