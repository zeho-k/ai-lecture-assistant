"""Persistent course, practice and review state for the twelve application screens."""
import json
import os
import uuid
from datetime import datetime, timedelta, timezone

from storage import library_db as db

DAILY_LIMIT = 10


def today():
    return datetime.now(timezone(timedelta(hours=9))).date().isoformat()


def courses(user):
    with db.database() as conn:
        return [r["name"] for r in conn.execute(
            "SELECT name FROM courses WHERE owner=? UNION SELECT course AS name FROM lectures WHERE owner=? ORDER BY name",
            (user, user)).fetchall()]


def add_course(user, name):
    name = name.strip()
    if not name or len(name) > 30:
        raise ValueError("과목명을 1~30자로 입력해 주세요.")
    with db.database() as conn:
        existing = conn.execute("SELECT id FROM lectures WHERE owner=? AND course=? LIMIT 1", (user, name)).fetchone()
        if existing or not conn.execute("INSERT INTO courses(owner,name) VALUES(?,?) ON CONFLICT DO NOTHING",
                                        (user, name)).rowcount:
            raise ValueError("이미 등록한 과목입니다.")


def lectures(user):
    with db.database() as conn:
        return [dict(r) for r in conn.execute("""
          SELECT l.id,l.course,l.session,d.created,d.files,d.has_notes,d.bytes
          FROM lectures l LEFT JOIN lecture_details d ON d.lecture=l.id WHERE l.owner=? ORDER BY l.id DESC
        """, (user,)).fetchall()]


def set_details(conn, lecture, preview):
    conn.execute("INSERT INTO lecture_details(lecture,created,files,has_notes,bytes) VALUES(?,?,?,?,?) "
                 "ON CONFLICT(lecture) DO NOTHING", (lecture, today(), len(preview.get("files", [1])),
                 int(bool(preview["paragraphs"])), preview.get("size", 0)))


def change_password(user, old, new):
    if len(new) < 8:
        raise ValueError("새 비밀번호는 8자 이상 입력해 주세요.")
    with db.database() as conn:
        row = conn.execute("SELECT salt,digest FROM users WHERE id=?", (user,)).fetchone()
        if not row or not db.hmac.compare_digest(row["digest"], db.password_digest(old, row["salt"])):
            raise ValueError("현재 비밀번호가 올바르지 않습니다.")
        salt = os.urandom(16)
        if not conn.execute("UPDATE users SET salt=?,digest=? WHERE id=? AND digest=?",
                            (salt, db.password_digest(new,salt), user, row["digest"])).rowcount:
            raise ValueError("비밀번호가 변경되었습니다. 다시 확인해 주세요.")


def remove_data(user, course=None, *, account=False):
    if db.postgres_enabled():
        from storage.cloud_jobs import pending_jobs, delete_cloud_lecture
        for job in pending_jobs(user):
            if course is None or job["course"] == course:
                try:
                    delete_cloud_lecture(user, job_id=job["id"])
                except Exception as exc:
                    raise ValueError(f"{job['session']} 삭제에 실패했습니다. 다시 시도해 주세요.") from exc
    for row in lectures(user):
        if course is None or row["course"] == course:
            try:
                db.delete_lecture(user, row["id"])
            except Exception as exc:
                raise ValueError(f"{row['session']} 삭제에 실패했습니다. 다시 시도해 주세요.") from exc
    with db.database() as conn:
        if not db.postgres_enabled():
            if course is None:
                conn.execute("DELETE FROM local_jobs WHERE owner=?", (user,))
            else:
                conn.execute("DELETE FROM local_jobs WHERE owner=? AND course=?", (user,course))
        if course is None:
            conn.execute("DELETE FROM courses WHERE owner=?", (user,))
        else:
            conn.execute("DELETE FROM courses WHERE owner=? AND name=?", (user,course))
        if account:
            if db.postgres_enabled():
                conn.execute("DELETE FROM analysis_usage WHERE owner=?", (user,))
            conn.execute("DELETE FROM users WHERE id=?", (user,))


def used_today(user):
    with db.database() as conn:
        row = conn.execute("SELECT used FROM quiz_usage WHERE owner=? AND day=?", (user,today())).fetchone()
        return row["used"] if row else 0


def new_quiz(user, questions, *, count_usage=True):
    if not questions:
        raise ValueError("선택한 범위가 너무 짧습니다. 범위를 넓혀 주세요.")
    run = uuid.uuid4().hex
    body = {"questions": questions, "answers": {}, "index": 0, "results": []}
    with db.database() as conn:
        if count_usage:
            row = conn.execute("INSERT INTO quiz_usage(owner,day,used) VALUES(?,?,1) ON CONFLICT(owner,day) "
                               "DO UPDATE SET used=quiz_usage.used+1 WHERE quiz_usage.used<? RETURNING used",
                               (user,today(),DAILY_LIMIT)).fetchone()
            if not row:
                raise ValueError("오늘 생성 가능 횟수를 모두 사용했습니다.")
        conn.execute("INSERT INTO quiz_runs VALUES(?,?,?,?,?)",(run,user,"draft",json.dumps(body),today()))
        for lecture in {q["lecture"] for q in questions}:
            if not conn.execute("INSERT INTO quiz_sources SELECT ?,id FROM lectures WHERE id=? AND owner=?",
                                (run,lecture,user)).rowcount:
                raise ValueError("자료가 삭제되었습니다. 과목 목록을 확인해 주세요.")
    return run


def quiz_run(user, run):
    with db.database() as conn:
        row = conn.execute("SELECT body,status FROM quiz_runs WHERE id=? AND owner=?",(run,user)).fetchone()
        if row:
            return json.loads(row["body"]), row["status"]
        return None, None


def recent_runs(user):
    with db.database() as conn:
        return conn.execute("SELECT r.id,r.created,r.status,min(l.session) AS session FROM quiz_runs r "
                            "JOIN quiz_sources s ON s.run=r.id JOIN lectures l ON l.id=s.lecture "
                            "WHERE r.owner=? GROUP BY r.id,r.created,r.status ORDER BY r.created DESC,r.id", (user,)).fetchall()


def save_draft(user, run, body):
    with db.database() as conn:
        conn.execute("UPDATE quiz_runs SET body=? WHERE id=? AND owner=? AND status='draft'",
                     (json.dumps(body),run,user))


def finish(user, run, body, *, retry_index=None):
    with db.database() as conn:
        # Claim the submission atomically. Parallel submissions cannot duplicate attempts.
        if retry_index is None:
            claimed = conn.execute("UPDATE quiz_runs SET status='done' WHERE owner=? AND id=? AND status='draft'",
                                   (user,run)).rowcount
            if not claimed:
                return
            indexes = range(len(body["questions"]))
        else:
            row = conn.execute("UPDATE quiz_runs SET status='done' WHERE owner=? AND id=? AND status='done' RETURNING body",
                               (user,run)).fetchone()
            if not row:
                return
            saved = json.loads(row["body"])
            if saved["results"][retry_index]["score"] is not None:
                return
            saved["results"][retry_index] = body["results"][retry_index]
            body = saved
            indexes = [retry_index]
        for idx in indexes:
            q, result = body["questions"][idx], body["results"][idx]
            if result["score"] is None:
                continue
            row = conn.execute("INSERT INTO attempts(lecture,question,answer,score,feedback) "
                "SELECT id,?,?,?,? FROM lectures WHERE id=? AND owner=? RETURNING id",
                (json.dumps(q),body["answers"].get(str(idx),"") or "",result["score"],result["feedback"],q["lecture"],user)).fetchone()
            if row:
                conn.execute("INSERT INTO attempt_meta(attempt,day) VALUES(?,?)",(row["id"],today()))
        conn.execute("UPDATE quiz_runs SET body=? WHERE owner=? AND id=?",(json.dumps(body),user,run))


def review(user, attempt, checked):
    with db.database() as conn:
        conn.execute("INSERT INTO attempt_meta(attempt,reviewed) SELECT a.id,? FROM attempts a JOIN lectures l "
                     "ON l.id=a.lecture WHERE a.id=? AND l.owner=? AND a.score<1 "
                     "ON CONFLICT(attempt) DO UPDATE SET reviewed=excluded.reviewed",(int(checked),attempt,user))
