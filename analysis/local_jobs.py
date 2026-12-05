"""Run local analysis in the background and commit each completed lecture atomically."""
import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

from storage import library_db as db
from storage import workspace_db as records
from analysis.materials import collect_pages, collect_transcript, extract_material
from analysis.matching import LectureMatcher
from analysis.study import ai_configured, generate_unit, study_units

_pool = ThreadPoolExecutor(max_workers=1)


@lru_cache(maxsize=1)
def matcher():
    return LectureMatcher()


def submit(user, course, session, material, transcript, raw, notes, file_count=1):
    digest = hashlib.sha256(json.dumps([user,course,session,material,transcript]).encode())
    digest.update(hashlib.sha256(raw).digest())
    digest.update(hashlib.sha256(notes).digest())
    key = digest.hexdigest()
    with db.database() as conn:
        done = conn.execute("SELECT id FROM lectures WHERE owner=? AND fingerprint=?", (user,key)).fetchone()
        if done:
            return done["id"]
        inserted = conn.execute("INSERT INTO local_jobs(id,owner,course,session,material,transcript,raw,notes,"
                    "created_at,file_count,status) VALUES(?,?,?,?,?,?,?,?,?,?,'queued') ON CONFLICT DO NOTHING",
                    (key,user,course,session,material,transcript,raw,notes,records.today(),file_count)).rowcount
    if inserted:
        _pool.submit(process,key)


def process(key):
    try:
        with db.database() as conn:
            job = conn.execute("UPDATE local_jobs SET status='working',worker=? WHERE id=? AND status='queued' RETURNING *",
                               (os.getpid(),key)).fetchone()
        if not job:
            return
        preview = {k:job[k] for k in ("course","session","material","transcript")}
        preview.update(collect_pages(job["material"],job["raw"],extract_material))
        if not any(preview["pages"]):
            raise ValueError("텍스트를 추출할 수 없습니다. 문자 인식된 PDF를 올려 주세요.")
        preview.update(collect_transcript(job["transcript"], job["notes"]))
        preview["matches"] = matcher().match(preview["pages"],preview["paragraphs"]) if preview["paragraphs"] else []
        preview.update(pdf_bytes=job["raw"],size=len(job["raw"])+len(job["notes"]))
        if ai_configured():
            preview["generated"] = {str(u["page"]):generate_unit(preview,u) for u in study_units(preview)}
        with db.database() as conn:
            if conn.execute("DELETE FROM local_jobs WHERE id=? AND status='working' AND worker=?",
                            (key,os.getpid())).rowcount:
                db.persist_lecture(conn,job["owner"],preview,fingerprint=key)
    except Exception as exc:
        reason = str(exc) if isinstance(exc,(ValueError,FileNotFoundError)) else "분석 중 오류가 발생했습니다. 다시 시도해 주세요."
        with db.database() as conn:
            conn.execute("UPDATE local_jobs SET status='failed',error_message=? WHERE id=?", (reason,key))


def pending_jobs(user):
    with db.database() as conn:
        conn.execute("UPDATE local_jobs SET status='failed',error_message='서버가 재시작되었습니다. 재처리를 눌러 주세요.' "
                     "WHERE owner=? AND status='working' AND worker<>?",(user,os.getpid()))
        rows = [dict(r) for r in conn.execute("SELECT id,course,session,material,transcript,created_at,file_count,status,"
                           "error_message FROM local_jobs WHERE owner=? ORDER BY created_at DESC",(user,)).fetchall()]
    for r in rows:
        if r["status"]=="queued":
            _pool.submit(process,r["id"])
    return rows


def retry(user, key):
    with db.database() as conn:
        updated = conn.execute("UPDATE local_jobs SET status='queued',error_message=NULL WHERE owner=? AND id=? AND status='failed'",
                               (user,key)).rowcount
    if updated:
        _pool.submit(process,key)


def delete_job(user,key):
    with db.database() as conn:
        conn.execute("DELETE FROM local_jobs WHERE id=? AND owner=?",(key,user))
