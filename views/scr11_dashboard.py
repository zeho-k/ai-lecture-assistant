from datetime import date, timedelta
import pandas as pd
import streamlit as st
import library_db as db
import workspace_db as records
from navigation import go, user
from views.scr03_course import course
from study_ui import practice_link


def dashboard():
    st.title("학습 대시보드")
    a,b = st.columns(2)
    course = a.selectbox("과목",["전체",*records.courses(user())])
    period = b.selectbox("기간",["최근 30일","최근 7일","전체"])
    all_rows = db.history(user())
    days = 30 if period=="최근 30일" else 7
    since = (date.fromisoformat(records.today())-timedelta(days=days-1)).isoformat()
    rows = [r for r in all_rows if (course=="전체" or r["course"]==course) and
            (period=="전체" or (r["day"] and r["day"]>=since))]
    if not rows:
        st.info("이 기간에는 풀이 기록이 없습니다." if all_rows else "아직 풀이 기록이 없습니다.")
        practice_link()
        return
    correct = sum(r["score"]==1 for r in rows)
    a,b,c = st.columns(3)
    a.metric("푼 문제",len(rows)); b.metric("정답률",f"{correct/len(rows):.0%}"); c.metric("오답",len(rows)-correct)
    df = pd.DataFrame([{"회차":r["course"]+" · "+r["session"],"단원":r["question"]["topic"],"정답":r["score"]==1} for r in rows])
    st.subheader("회차별 정답률")
    st.bar_chart(df.groupby("회차")["정답"].mean().mul(100).rename("정답률 (%)"))
    st.subheader("취약 단원 TOP 5")
    stats = df.groupby("단원")["정답"].agg(["mean","count"]).sort_values("mean").head(5)
    st.bar_chart(stats["mean"].mul(100).rename("정답률 (%)"),horizontal=True)
    for topic,row in stats.iterrows():
        with st.container(horizontal=True):
            st.write(f"{topic} · 풀이 {int(row['count'])}개 · 정답률 {row['mean']:.0%}")
            if st.button("복습하기",key="weak_"+topic):
                go("wrong",review_filter={"topic":topic,"course":course})
