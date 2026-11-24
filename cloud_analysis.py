"""Process one stage per queue delivery to checkpoint completed AI calls."""
import json
import os

import requests
import time
from urllib.parse import urlsplit
from psycopg.types.json import Jsonb

from cloud_jobs import enqueue, read_source, source_blob
from library_db import postgres_connection
from materials import collect_pages, extract_material, extract_transcript
from study import ask_model, generate_unit, study_units
from matching_rules import select_match, transcript_for_matching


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


def vector_matches(conn, job_id, preview):
    rows = conn.execute("""
        SELECT t.position AS paragraph, matches.position AS page, matches.score
        FROM chunks t LEFT JOIN LATERAL (
            SELECT p.position, 1 - (p.embedding <=> t.embedding) AS score FROM chunks p
            WHERE p.job=t.job AND p.kind='page' ORDER BY score DESC, p.position LIMIT 2
        ) matches ON true WHERE t.job=%s AND t.kind='transcript'
        ORDER BY t.position, matches.score DESC, matches.position
    """, (job_id,)).fetchall()
    ranked = [[] for _ in preview["paragraphs"]]
    for row in rows:
        if row["page"]:
            ranked[row["paragraph"]-1].append((row["page"], row["score"]))
    return [select_match(candidates) for candidates in ranked]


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


def advance(job_id):
    with postgres_connection() as conn:
        job = conn.execute("SELECT * FROM analysis_jobs WHERE id=%s FOR UPDATE", (job_id,)).fetchone()
        if not job or job["status"] not in ("queued", "working"):
            return
        preview = job["preview"]
        if preview is None:
            preview = {field: job[field] for field in ("course", "session", "material", "transcript")}
            from materials import render_page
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
            preview.update(job_id=str(job_id), generated={}, size=len(raw)+len(notes),
                           paragraphs=extract_transcript(notes) if notes else [])
            if not any(preview["pages"]):
                raise ValueError("텍스트가 있는 PDF 또는 PPTX가 필요합니다.")
        elif "matches" not in preview:
            if embed_next(conn, job_id, preview):
                preview["matches"] = vector_matches(conn, job_id, preview)
        else:
            units = study_units(preview)
            unit = next((u for u in units if str(u["page"]) not in preview["generated"]), None)
            if unit:
                preview["generated"][str(unit["page"])] = generate_unit(preview, unit)
            else:
                outline = [{"페이지": p, "요약": item["summary"]} for p, item in preview["generated"].items()]
                result = ask_model('페이지별 요약과 보충 설명을 종합해 전체 강의를 한국어로 요약하세요. '
                                   '각 주장에 (교재 n쪽) 또는 (녹취 문단 n)을 붙이고 JSON {"summary":"..."}로 답하세요.',
                                   {"페이지별 요약": outline, "보충 설명": [(i, body) for i, (body, match) in
                                    enumerate(zip(preview["paragraphs"], preview["matches"]), 1) if match[0] is None]})
                if not isinstance(result.get("summary"), str) or not result["summary"].strip():
                    raise ValueError("전체 강의 요약이 비어 있습니다.")
                preview["lecture_summary"] = result["summary"]
                lecture = conn.execute("INSERT INTO lectures(owner,fingerprint,course,session,payload) "
                                       "VALUES(%s,%s,%s,%s,%s) RETURNING id",
                                       (job["owner"], str(job_id), job["course"], job["session"],
                                        json.dumps(preview, ensure_ascii=False))).fetchone()
                conn.execute("UPDATE analysis_jobs SET status='done', lecture=%s, preview=NULL WHERE id=%s",
                             (lecture["id"], job_id))
                from workspace_db import set_details
                from library_db import PostgresQueries
                set_details(PostgresQueries(conn), lecture["id"], preview)
                return
        conn.execute("UPDATE analysis_jobs SET status='working',preview=%s WHERE id=%s", (Jsonb(preview), job_id))
        enqueue(job_id)
