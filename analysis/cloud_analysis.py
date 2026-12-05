"""Process one stage per queue delivery to checkpoint completed AI calls."""
import json
import os

import requests
import time
from urllib.parse import urlsplit
from psycopg.types.json import Jsonb

from storage.cloud_jobs import enqueue, read_source, source_blob
from storage.library_db import postgres_connection
from analysis.materials import TRANSCRIPT_CHUNK_LIMIT, collect_pages, collect_transcript, extract_material, split_long_paragraph
from analysis.study import ask_model, contains_quote, generate_recording_explanation, generate_unit, study_units
from analysis.matching_rules import transcript_for_matching


MATCH_BATCH_SIZE = 6
MATCHING_VERSION = 3
LECTURE_SUMMARY_VERSION = 2
TRANSCRIPT_WINDOW = 12000


def embedding(text):
    # Bound even non-Latin input by UTF-8 bytes, then pool long passages.
    pieces, part, size = [], [], 0
    for char in text:
        width = len(char.encode())
        if size + width > 6000:
            pieces.append("".join(part))
            part, size = [], 0
        part.append(char)
        size += width
    pieces.append("".join(part))
    total = None
    for start in range(0, len(pieces), 16):
        batch = pieces[start:start + 16]
        response = requests.post(os.environ["AZURE_OPENAI_ENDPOINT"].rstrip("/") + "/openai/v1/embeddings",
            headers={"api-key": os.environ["AZURE_OPENAI_API_KEY"]},
            json={"model": os.environ["AZURE_OPENAI_EMBEDDING_DEPLOYMENT"], "input": batch},
            timeout=(5, 60), allow_redirects=False)
        response.raise_for_status()
        vectors = sorted(response.json()["data"], key=lambda item: item["index"])
        if [v["index"] for v in vectors] != list(range(len(batch))):
            raise ValueError("임베딩 응답 개수가 맞지 않습니다.")
        for piece, record in zip(batch, vectors):
            values = record["embedding"]
            if total is None:
                total = [0.] * len(values)
            total = [a + b * len(piece) for a, b in zip(total, values, strict=True)]
    return json.dumps(total, allow_nan=False)


def embed_next(conn, job_id, preview):
    complete = {(row["kind"], row["position"]) for row in
                conn.execute("SELECT kind,position FROM chunks WHERE job=%s", (job_id,))}
    pending = [(kind, pos, body) for kind, items in (("page", preview["pages"]), ("transcript", preview["paragraphs"]))
               for pos, body in enumerate(items, 1) if body.strip() and (kind, pos) not in complete]
    for kind, position, body in pending[:4]:
        text = transcript_for_matching(body) if kind == "transcript" else body
        conn.execute("INSERT INTO chunks(job,kind,position,body,embedding) VALUES(%s,%s,%s,%s,%s::vector)",
                     (job_id, kind, position, body, embedding(text)))
    return len(pending) <= 4


def match_next(conn, job_id, preview):
    progress = preview.setdefault("match_progress", [])
    offset = len(progress)
    start = offset + 1
    end = min(offset + MATCH_BATCH_SIZE, len(preview["paragraphs"]))
    refs = preview.get("recording_refs")
    previous_page = progress[-1][0] if progress else None
    if refs and offset < end:
        recording = refs[offset][0]
        end = next((i for i in range(offset + 1, end) if refs[i][0] != recording), end)
        if offset and refs[offset - 1][0] != recording:
            previous_page = None
    paragraphs = preview["paragraphs"][offset:end]
    ranked = {number: {} for number in range(start, start + len(paragraphs))}
    rows = conn.execute("""
        SELECT t.position AS paragraph, matches.position AS page, matches.score
        FROM chunks t CROSS JOIN LATERAL (
            SELECT p.position, 1 - (p.embedding <=> t.embedding) AS score FROM chunks p
            WHERE p.job=t.job AND p.kind='page' ORDER BY score DESC, p.position LIMIT 6
        ) matches WHERE t.job=%s AND t.kind='transcript' AND t.position BETWEEN %s AND %s
        ORDER BY t.position, matches.score DESC, matches.position
    """, (job_id, start, start + len(paragraphs) - 1)).fetchall()
    for row in rows:
        ranked[row["paragraph"]][row["page"]] = row["score"]

    candidates = [
        {"paragraph": number, "text": " ".join(body.split()), "pages": list(ranked[number])}
        for number, body in enumerate(paragraphs, start)
        if ranked[number]
    ]
    excerpts = {
        page: " ".join(preview["pages"][page - 1].split())[:1000]
        for candidate in candidates for page in candidate["pages"]
    }
    classified = {}
    if candidates:
        result = ask_model(
            '녹취 문단마다 설명 대상과 구체적으로 같은 개념, 사례, 절차가 있는 후보 교재 페이지를 하나 선택하세요. '
            '교재와 녹취의 언어가 달라도 전문용어 번역과 음성 인식 오류를 문맥으로 판단하세요. '
            '강의 전체 주제만 같거나 후보를 구분할 근거가 부족하거나 교재에 없는 설명이면 page에 null을 넣으세요. '
            '직전 문단의 연결 위치와 문단 순서는 여러 후보의 근거가 비슷할 때 참고하세요. 강의가 앞뒤 페이지를 오갈 수 있습니다. '
            'page는 해당 녹취의 pages 목록에서만 선택하세요. 선택한 경우 교재와 녹취에서 서로 연결을 뒷받침하는 '
            '구체적인 원문 구절을 각각 그대로 인용하세요. 후보를 받는 모든 문단에 대해 JSON '
            '{"matches":[{"paragraph":1,"page":2,"page_quote":"교재 인용","transcript_quote":"녹취 인용"}]} 형식으로 답하세요.',
            {"녹취": candidates, "교재": excerpts, "직전 문단의 연결 페이지": previous_page},
        )
        entries = result.get("matches")
        if not isinstance(entries, list) or any(
            not isinstance(entry, dict) or type(entry.get("paragraph")) is not int for entry in entries
        ):
            raise ValueError("녹취 연결 응답 형식을 확인할 수 없습니다.")
        classified = {entry["paragraph"]: entry for entry in entries}
        if len(classified) != len(entries) or classified.keys() != {c["paragraph"] for c in candidates}:
            raise ValueError("녹취 연결 응답의 문단 번호를 확인할 수 없습니다.")

    if "match_reasons" not in preview:
        preview["match_reasons"] = [
            None if page is not None else "미매칭 사유 미기록" for page, _ in progress
        ]
    reasons = preview["match_reasons"]
    for number, body in enumerate(paragraphs, start):
        entry = classified.get(number, {})
        page = entry.get("page")
        scores = ranked[number]
        if not scores:
            reason = "후보 페이지 없음"
        elif page is None:
            reason = "모델이 연결하지 않음"
        elif type(page) is not int or page not in scores:
            reason = "후보 밖 페이지"
        elif not contains_quote(entry.get("page_quote"), excerpts[page]):
            reason = "교재 인용 불일치"
        elif not contains_quote(entry.get("transcript_quote"), body):
            reason = "녹취 인용 불일치"
        else:
            reason = None
        reasons.append(reason)
        if reason is None:
            progress.append((page, scores[page]))
        else:
            progress.append((None, next(iter(scores.values()), None)))

    if len(progress) == len(preview["paragraphs"]):
        previous = preview.pop("previous_matches", progress)
        for old, new in zip(previous, progress, strict=True):
            if old[0] != new[0]:
                for page in (old[0], new[0]):
                    preview["generated"].pop(str(page), None)
                    if "recorded_explanations" in preview:
                        preview["recorded_explanations"].pop(str(page), None)
        preview["matches"] = preview.pop("match_progress")
        preview["matching_version"] = MATCHING_VERSION


def read_pages(filename, raw):
    pages = extract_material(filename, raw)
    missing = [i for i, body in enumerate(pages, 1) if not body.strip()]
    endpoint = os.getenv("DOCUMENT_INTELLIGENCE_ENDPOINT", "").rstrip("/")
    if not (filename.lower().endswith(".pdf") and missing and endpoint):
        return pages
    headers = {"Ocp-Apim-Subscription-Key": os.environ["DOCUMENT_INTELLIGENCE_KEY"]}
    response = requests.post(endpoint + "/documentintelligence/documentModels/prebuilt-read:analyze",
        params={"api-version": "2024-11-30", "pages": ",".join(map(str, missing))},
        headers=headers | {"Content-Type": "application/pdf"}, data=raw, timeout=(5, 60), allow_redirects=False)
    response.raise_for_status()
    operation = response.headers["Operation-Location"]
    if urlsplit(operation)[:2] != urlsplit(endpoint)[:2]:
        raise ValueError("OCR 작업 주소를 확인할 수 없습니다.")
    for _ in range(45):
        time.sleep(2)
        response = requests.get(operation, headers=headers, timeout=(5, 20), allow_redirects=False)
        response.raise_for_status()
        result = response.json()
        if result["status"] == "succeeded":
            for page in result["analyzeResult"]["pages"]:
                n = page["pageNumber"]
                if n in missing:
                    pages[n-1] = "\n".join(line["content"] for line in page.get("lines", []))
            return pages
        if result["status"] not in ("notStarted", "running"):
            break
    raise ValueError("스캔 PDF의 문자 인식이 완료되지 않았습니다.")


def summarize_transcript_next(preview):
    """Read the next part of the recording in its original order."""
    progress = preview.get("summary_progress", {})
    index, offset = progress.get("cursor", (0, 0))
    paragraphs = preview["paragraphs"]
    refs = preview.get("recording_refs")
    excerpts, pages = [], {}
    remaining = TRANSCRIPT_WINDOW
    while index < len(paragraphs) and remaining:
        paragraph = paragraphs[index]
        text = paragraph[offset:offset + remaining]
        page = preview["matches"][index][0]
        excerpt = {"문단": index + 1, "녹취": text, "관련 교재 위치": page}
        if refs:
            excerpt["수업 녹취 파일 순서"] = refs[index][0] + 1
        excerpts.append(excerpt)
        if page is not None and len(pages) < 8:
            pages[page] = preview["pages"][page - 1][:600]
        remaining -= len(text)
        offset += len(text)
        if offset == len(paragraph):
            index += 1
            offset = 0

    result = ask_model(
        '녹취를 제공된 수업 및 문단 순서로 읽어 강의 노트를 작성하세요. '
        '파일이 바뀌면 다음 수업의 녹취입니다. 이전 노트가 있으면 이어 정리하세요. '
        '교수의 설명 순서를 따라 개념의 관계, 예시, 질문, 보충 설명, 시험 관련 강조를 보존하세요. '
        '관련 교재는 용어를 확인하는 데 사용하세요. 녹취가 설명하지 않은 교재 내용을 교수 발언으로 적지 마세요. '
        '관련 교재 위치가 없는 녹취도 강의 내용이면 포함하세요. '
        '근거는 입력에 있는 번호만 사용해 (녹취 문단 n)과 해당하는 경우 (교재 n쪽)으로 표시하세요. '
        '주제별 소제목을 사용하고 중복을 줄여 6,000자 이내의 한국어 JSON {"summary":"강의 노트"}를 반환하세요.',
        {"이전 노트": progress.get("draft", ""), "다음 녹취": excerpts, "관련 교재 발췌": pages},
    )
    summary = result.get("summary")
    if not isinstance(summary, str) or not summary.strip() or len(summary) > 8000:
        raise ValueError("전체 강의 노트의 형식을 확인할 수 없습니다.")
    if index < len(paragraphs):
        preview["summary_progress"] = {"cursor": [index, offset], "draft": summary}
    else:
        preview.pop("summary_progress", None)
        preview["lecture_summary"] = summary
        preview["summary_version"] = LECTURE_SUMMARY_VERSION


def rechunk_transcript(conn, job_id, preview):
    paragraphs = preview["paragraphs"]
    if not any(len(paragraph) > TRANSCRIPT_CHUNK_LIMIT for paragraph in paragraphs):
        return
    parts = [list(split_long_paragraph(paragraph)) for paragraph in paragraphs]
    preview["paragraphs"] = [chunk for chunks in parts for chunk in chunks]
    if preview.get("recording_refs"):
        refs, counts = [], {}
        for (file_index, _), chunks in zip(preview["recording_refs"], parts, strict=True):
            previous_count = counts.get(file_index, 0)
            counts[file_index] = previous_count + len(chunks)
            refs.extend((file_index, n) for n in range(previous_count + 1, counts[file_index] + 1))
        preview["recording_refs"] = refs
    # References use paragraph numbers, so split text requires new derived results.
    for key in ("matches", "previous_matches", "match_progress", "match_reasons", "matching_version",
                "summary_progress", "lecture_summary", "summary_version", "recorded_explanations"):
        preview.pop(key, None)
    preview["generated"] = {}
    conn.execute("DELETE FROM chunks WHERE job=%s AND kind='transcript'", (job_id,))


def advance(job_id, *, rematch=False):
    with postgres_connection() as conn:
        job = conn.execute("SELECT * FROM analysis_jobs WHERE id=%s FOR UPDATE", (job_id,)).fetchone()
        if not job or job["status"] not in ("queued", "working", "done"):
            return
        preview = job["preview"]
        if job["status"] == "done" and preview is None:
            if not rematch:
                return
            saved = conn.execute("SELECT payload FROM lectures WHERE id=%s AND owner=%s",
                                 (job["lecture"], job["owner"])).fetchone()
            if not saved:
                return
            preview = json.loads(saved["payload"])
            if not preview["paragraphs"]:
                return
            if preview.get("matching_version") != MATCHING_VERSION:
                preview["previous_matches"] = preview.pop("matches")
                preview.pop("match_reasons", None)
                preview.pop("summary_version", None)
            elif preview.get("summary_version") == LECTURE_SUMMARY_VERSION and "recorded_explanations" in preview:
                return
        if preview is not None:
            rechunk_transcript(conn, job_id, preview)
        if preview is None:
            preview = {field: job[field] for field in ("course", "session", "material", "transcript")}
            from analysis.materials import render_page
            import pypdfium2 as pdfium
            def save_image(content, number, index):
                try:
                    image = render_page(content, number - 1)
                except (pdfium.PdfiumError, ValueError, OSError):
                    return
                source_blob(job_id, f"pages/{index}.png").upload_blob(image, overwrite=True)
            raw = read_source(job_id, "material")
            notes = read_source(job_id, "transcript") if job["transcript"] else b""
            preview.update(collect_pages(job["material"], raw, read_pages, save_image))
            preview.update(collect_transcript(job["transcript"], notes))
            preview.update(job_id=str(job_id), generated={}, size=len(raw)+len(notes))
            if not any(preview["pages"]):
                raise ValueError("텍스트가 있는 PDF 또는 PPTX가 필요합니다.")
        elif "matches" not in preview:
            if "match_progress" in preview or embed_next(conn, job_id, preview):
                match_next(conn, job_id, preview)
        elif preview["paragraphs"] and preview.get("summary_version") != LECTURE_SUMMARY_VERSION:
            summarize_transcript_next(preview)
        else:
            units = study_units(preview)
            recorded = preview.setdefault("recorded_explanations", {})
            unit = next((u for u in units if str(u["page"]) not in preview["generated"]), None)
            recorded_unit = next((u for u in units if u["linked"] and str(u["page"]) not in recorded), None)
            if unit:
                preview["generated"][str(unit["page"])] = generate_unit(preview, unit)
            elif recorded_unit:
                recorded[str(recorded_unit["page"])] = generate_recording_explanation(recorded_unit["linked"])
            else:
                if not preview["paragraphs"]:
                    outline = [{"페이지": p, "요약": item["summary"]} for p, item in preview["generated"].items()]
                    result = ask_model('페이지별 요약을 종합해 전체 강의를 한국어로 요약하세요. '
                                       '각 주장에 (교재 n쪽)을 붙이고 JSON {"summary":"..."}로 답하세요.',
                                       {"페이지별 요약": outline})
                    if not isinstance(result.get("summary"), str) or not result["summary"].strip():
                        raise ValueError("전체 강의 요약이 비어 있습니다.")
                    preview["lecture_summary"] = result["summary"]
                lecture = conn.execute("INSERT INTO lectures(owner,fingerprint,course,session,payload) "
                                       "VALUES(%s,%s,%s,%s,%s) ON CONFLICT(owner,fingerprint) "
                                       "DO UPDATE SET payload=excluded.payload RETURNING id",
                                       (job["owner"], str(job_id), job["course"], job["session"],
                                        json.dumps(preview, ensure_ascii=False))).fetchone()
                conn.execute("UPDATE analysis_jobs SET status='done', lecture=%s, preview=NULL, error_message=NULL WHERE id=%s",
                             (lecture["id"], job_id))
                from storage.workspace_db import set_details
                from storage.library_db import PostgresQueries
                set_details(PostgresQueries(conn), lecture["id"], preview)
                return
        status = "done" if job["status"] == "done" else "working"
        conn.execute("UPDATE analysis_jobs SET status=%s,preview=%s,error_message=NULL WHERE id=%s",
                     (status, Jsonb(preview), job_id))
        enqueue(job_id)
