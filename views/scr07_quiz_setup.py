import random
import streamlit as st
from storage import workspace_db as records
from views.navigation import current, go, link, user
from analysis.study import ai_configured, ask_model, local_questions, study_units, keyword_rows
from views.study_ui import KINDS


def make_questions(lecture, units, kinds, count, terms):
    if ai_configured():
        source = [{"page":u["page"],"교재":lecture["pages"][u["page"]-1],"녹취":u["linked"]} for u in units]
        result = ask_model('요청 범위와 유형에 맞는 서로 다른 한국어 시험 문제를 최대 요청 개수까지 만드세요. '
                           'JSON {"questions":[{"page":1,"kind":"객관식","prompt":"질문","options":["보기"],'
                           '"answer":"정답","source":"해당 페이지 교재 또는 녹취에서 그대로 인용한 문장",'
                           '"explanation":"정답인 이유"}]} 형식입니다. 객관식은 다른 보기 네 개, answer는 보기 중 하나입니다.',
                           {"자료":source,"선택 키워드":terms,"유형":kinds,"개수":count})
        by_page = {u["page"]:u for u in units}
        questions = []
        for q in result.get("questions",[]):
            if not isinstance(q,dict) or type(q.get("page")) is not int or q["page"] not in by_page or q.get("kind") not in kinds:
                continue
            if not all(isinstance(q.get(k),str) and q[k].strip() for k in ("prompt","answer","source","explanation")):
                continue
            unit = by_page[q["page"]]
            if not any(q["source"] in t for t in [lecture["pages"][q["page"]-1],*(t for _,t in unit["linked"])]):
                continue
            if q["kind"]=="객관식":
                options = q.get("options")
                if (not isinstance(options,list) or len(options)!=4 or not all(isinstance(o,str) and o.strip() for o in options)
                        or len(set(options))!=4 or q["answer"] not in options):
                    continue
            questions.append(q | {"engine":"Azure OpenAI","topic":unit["title"]})
    else:
        questions = []
        for unit in units:
            page = str(unit["page"])
            cached = lecture.get("generated",{}).get(page,{}).get("questions")
            pool = cached or local_questions(unit,study_units(lecture))
            questions.extend(q for q in pool if q["kind"] in kinds)
        random.SystemRandom().shuffle(questions)
    unique = {}
    for q in questions:
        key = (q["kind"],q["prompt"])
        if key not in unique:
            refs = [i for i,(p,_) in enumerate(lecture["matches"],1) if p==q["page"]]
            unique[key] = q | {"lecture":st.session_state.lecture_id,"paragraph_ids":refs}
    return list(unique.values())[:count]


def setup():
    lecture = current()
    link("‹ 요약","summary")
    st.caption(lecture["course"]+" · "+lecture["session"])
    st.title("문제 만들기")
    modes = ["회차 전체","슬라이드 범위","선택한 키워드"]
    preset = st.session_state.get("scope_terms",[])
    mode = st.radio("범위",modes,index=2 if preset else 0,horizontal=True)
    units = study_units(lecture)
    terms = []
    if mode==modes[1]:
        count = len(lecture["pages"])
        start,end = st.slider("슬라이드 범위",1,count,(1,count)) if count>1 else (1,1)
        units = [u for u in units if start<=u["page"]<=end]
    elif mode==modes[2]:
        words = keyword_rows(lecture)
        terms = st.multiselect("키워드",list(words),default=[t for t in preset if t in words])
        pages = {p for t in terms for p in words[t]["pages"]}
        units = [u for u in units if u["page"] in pages]
    kinds = st.multiselect("문제 유형",KINDS,default=KINDS)
    count = st.number_input("문제 개수",5,20,10)
    left = max(0, records.DAILY_LIMIT-records.used_today(user()))
    st.caption(f"오늘 남은 생성 횟수 {left} / {records.DAILY_LIMIT}")
    if not left:
        st.info("오늘 생성 가능 횟수를 모두 사용했습니다.")
    if st.button("문제 생성",type="primary",disabled=not left):
        if not kinds or not units:
            st.error("문제 유형을 1개 이상 선택해 주세요." if not kinds else "선택한 범위가 너무 짧습니다. 범위를 넓혀 주세요.")
            return
        try:
            with st.spinner("선택한 범위에서 문제를 만드는 중입니다."):
                questions = make_questions(lecture,units,kinds,count,terms)
                run = records.new_quiz(user(),questions)
        except (ValueError,TypeError,KeyError) as exc:
            st.error(str(exc) if isinstance(exc,ValueError) else "문제 생성에 실패했습니다. 다시 시도해 주세요.")
            return
        message = f"선택한 근거에서 {len(questions)}문항을 만들었습니다."
        go("solve",run_id=run,notice=message)
