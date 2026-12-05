from pathlib import Path
import streamlit as st
from views.navigation import go, logout
from views.scr01_login import login
from views.scr02_home import home
from views.scr03_course import course
from views.scr04_upload import upload
from views.scr05_summary import summary
from views.scr06_keywords import keywords
from views.scr07_quiz_setup import setup
from views.scr08_quiz import solve
from views.scr09_result import results
from views.scr10_wrong_notes import wrong_notes
from views.scr11_dashboard import dashboard
from views.scr12_settings import settings


TITLE = "AI 강의자료·강의 녹음 통합 요약 및 시험 대비 웹 플랫폼"
ROOT = Path(__file__).parent


def main():
    st.set_page_config(page_title=TITLE,layout="wide")
    st.html(ROOT / "views" / "workspace.css")
    mapping = {"home":(home,"홈"),"course":(course,"과목 상세"),"upload":(upload,"자료 업로드"),
               "summary":(summary,"회차 요약"),"keywords":(keywords,"키워드·강조"),"setup":(setup,"문제 생성 설정"),
               "solve":(solve,"문제 풀이"),"result":(results,"채점 결과"),"wrong":(wrong_notes,"오답 노트"),
               "dashboard":(dashboard,"대시보드"),"settings":(settings,"설정")} if st.session_state.get("user_id") else {"login":(login,"로그인")}
    pages = {key:st.Page(fn,title=title,url_path=key,default=i==0) for i,(key,(fn,title)) in enumerate(mapping.items())}
    page = st.navigation(list(pages.values()),position="hidden")
    dest = st.session_state.pop("destination",None)
    if dest in pages and page.url_path != pages[dest].url_path:
        st.switch_page(pages[dest])
    if "home" in pages:
        with st.sidebar:
            st.header("AI 강의자료 요약")
            for key, icon in [("home","home"),("wrong","book"),("dashboard","bar_chart"),("settings","settings")]:
                if st.button(mapping[key][1],icon=f":material/{icon}:",key="nav_"+key,width="stretch",
                             type="primary" if page.title==mapping[key][1] else "tertiary"):
                    go(key,review_filter={})
            st.divider()
            st.caption(st.session_state.username)
            if st.button("로그아웃",key="nav_logout"):
                logout()
    if msg := st.session_state.pop("notice",None):
        st.success(msg)
    st.session_state.current_view = next(k for k,v in pages.items() if v.url_path==page.url_path)
    page.run()


if __name__ == "__main__":
    main()
