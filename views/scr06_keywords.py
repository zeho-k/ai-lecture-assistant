import streamlit as st
from views.navigation import current, go, link
from analysis.study import EMPHASIS, keyword_rows


def keywords():
    lecture = current()
    link("‹ 요약","summary")
    st.caption(lecture["course"]+" · "+lecture["session"])
    st.title("키워드·강조 구간")
    sort,search = st.columns(2)
    order = sort.selectbox("정렬",["중요도순","등장 순서","가나다순"])
    query = search.text_input("키워드 검색").strip().casefold()
    words = keyword_rows(lecture)
    rows = [w for w in words.values() if query in w["term"].casefold()]
    if order=="중요도순":
        rows.sort(key=lambda w:(w["importance"]!="높음",-w["mentions"]))
    elif order=="가나다순":
        rows.sort(key=lambda w:w["term"])
    selected = []
    if rows:
        event = st.dataframe([{"키워드":w["term"],"정의":w["definition"],"중요도":w["importance"],
                              "언급":w["mentions"],"슬라이드":", ".join(map(str,w["pages"]))} for w in rows],
                             hide_index=True,on_select="rerun",selection_mode="multi-row",key=f"terms_{order}_{query}_{st.session_state.lecture_id}")
        selected = [rows[i] for i in event.selection.rows if i<len(rows)]
        for w in selected:
            with st.expander(w["term"]+" · 근거 보기",expanded=True):
                for p in w["pages"]:
                    st.write(f"슬라이드 {p} · {lecture['pages'][p-1]}")
                    for i,(match,_) in enumerate(lecture["matches"],1):
                        if match==p:
                            st.text(f"녹음 문단 {i} · {lecture['paragraphs'][i-1]}")
    else:
        st.info("일치하는 키워드가 없습니다." if words else "추출된 키워드가 없습니다.")
    st.subheader("강조 구간")
    highlights = [(i,t,p) for i,(t,(p,_)) in enumerate(zip(lecture["paragraphs"],lecture["matches"]),1) if EMPHASIS.search(t)]
    if not highlights:
        st.caption("감지된 강조 구간이 없습니다.")
    for i,text,p in highlights:
        with st.container(border=True):
            st.write("★ "+text)
            st.caption(f"녹음 문단 {i} · "+(f"슬라이드 {p}" if p else "보충 설명"))
            if p and st.button("슬라이드로 이동",key=f"jump{i}"):
                go("summary",slide_idx=p)
    if st.button("선택한 키워드로 문제 만들기",type="primary",disabled=not selected):
        go("setup",scope_terms=[w["term"] for w in selected])
