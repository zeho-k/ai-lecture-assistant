import streamlit as st
from storage import library_db as db
from views.navigation import go


def login():
    _, center, _ = st.columns([1, 2.2, 1])
    with center, st.container(border=True, key="auth_card"):
        st.title("AI 강의자료·녹음 요약")
        st.caption("교재와 교수님 설명을 함께 복습하는 시험 대비 학습 공간")
        tabs = st.tabs(["로그인", "회원가입"], key=f"auth_tabs_{st.session_state.get('auth_version',0)}")
        for tab, register in zip(tabs, (False,True)):
            label = "회원가입" if register else "로그인"
            with tab, st.form(f"account_{register}"):
                username = st.text_input("아이디", key=f"username_{register}")
                password = st.text_input("비밀번호", type="password", key=f"password_{register}")
                confirmation = st.text_input("비밀번호 확인", type="password") if register else None
                if st.form_submit_button(label, type="primary", width="stretch"):
                    username = username.strip().casefold()
                    if not username or not password:
                        st.error("아이디와 비밀번호를 입력해 주세요.")
                    elif register and len(password) < 8:
                        st.error("비밀번호는 8자 이상 입력해 주세요.")
                    elif register and confirmation != password:
                        st.error("비밀번호 확인이 일치하지 않습니다.")
                    else:
                        try:
                            uid = db.authenticate(username,password,register)
                        except ValueError as exc:
                            st.error(str(exc))
                        else:
                            if register:
                                st.session_state.auth_version = st.session_state.get("auth_version",0)+1
                                go("login", notice="가입되었습니다. 아이디로 로그인해 주세요.")
                            else:
                                go("home", user_id=uid, username=username)
