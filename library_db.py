import hashlib
import hmac
import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path


def postgres_enabled():
    return bool(os.environ.get("LECTURE_DATABASE_URL"))


def postgres_connection():
    import psycopg
    from psycopg.rows import dict_row
    return psycopg.connect(os.environ["LECTURE_DATABASE_URL"], row_factory=dict_row, connect_timeout=8)


class PostgresQueries:
    """Share parameterized library queries with the SQLite development database."""
    def __init__(self, connection):
        self.connection = connection

    def execute(self, sql, params=()):
        return self.connection.execute(sql.replace("?", "%s"), params)


@contextmanager
def database():
    if postgres_enabled():
        with postgres_connection() as connection:
            yield PostgresQueries(connection)
        return
    path = Path(os.environ.get("LECTURE_DB_PATH", Path(__file__).parent / "data" / "library.sqlite3"))
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys = ON")
        db.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, salt BLOB NOT NULL, digest BLOB NOT NULL
            );
            CREATE TABLE IF NOT EXISTS lectures (
                id INTEGER PRIMARY KEY, owner INTEGER NOT NULL REFERENCES users, fingerprint TEXT NOT NULL,
                course TEXT NOT NULL, session TEXT NOT NULL, payload TEXT NOT NULL, UNIQUE(owner, fingerprint)
            );
            CREATE TABLE IF NOT EXISTS attempts (
                id INTEGER PRIMARY KEY, lecture INTEGER NOT NULL REFERENCES lectures, question TEXT NOT NULL,
                answer TEXT NOT NULL, score REAL NOT NULL, feedback TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS local_jobs (
                id TEXT PRIMARY KEY, owner INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                course TEXT NOT NULL, session TEXT NOT NULL, material TEXT NOT NULL, transcript TEXT NOT NULL,
                raw BLOB NOT NULL, notes BLOB NOT NULL, created_at TEXT NOT NULL, file_count INTEGER NOT NULL,
                status TEXT NOT NULL, error_message TEXT, worker INTEGER
            );
            CREATE TABLE IF NOT EXISTS pdf_sources (
                lecture INTEGER PRIMARY KEY REFERENCES lectures(id), content BLOB NOT NULL
            );
        """)
        db.executescript((Path(__file__).parent / "deploy" / "study.sql").read_text(encoding="utf-8"))
        with db:
            yield db
    finally:
        db.close()


def password_digest(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=1, maxmem=64*1024*1024)


def authenticate(name, password, register=False):
    name = name.strip().casefold()
    if not name or not password:
        raise ValueError("아이디와 비밀번호를 입력해 주세요.")
    with database() as db:
        if register:
            if len(password) < 8:
                raise ValueError("비밀번호를 8자 이상 입력해 주세요.")
            salt = os.urandom(16)
            row = db.execute("INSERT INTO users(name,salt,digest) VALUES(?,?,?) "
                             "ON CONFLICT(name) DO NOTHING RETURNING id",
                             (name, salt, password_digest(password, salt))).fetchone()
            if row:
                return row["id"]
            raise ValueError("이미 사용 중인 아이디입니다.")
        row = db.execute("SELECT * FROM users WHERE name=?", (name,)).fetchone()
        if row and hmac.compare_digest(row["digest"], password_digest(password, row["salt"])):
            return row["id"]
        raise ValueError("아이디와 비밀번호를 확인해 주세요.")


def save_lecture(user, lecture):
    if lecture.get("job_id"):
        with database() as db:
            row = db.execute("SELECT id FROM lectures WHERE owner=? AND fingerprint=?",
                             (user, lecture["job_id"])).fetchone()
            if row:
                return row["id"]
            raise ValueError("강의 자료가 삭제되었습니다. 자료함에서 다른 강의를 열어 주세요.")
    with database() as db:
        return persist_lecture(db, user, lecture)


def persist_lecture(db, user, lecture, fingerprint=None):
    identity = [lecture[k] for k in ("course", "session", "material", "transcript", "pages", "paragraphs")]
    fingerprint = fingerprint or hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()
    payload = json.dumps({k: v for k, v in lecture.items() if k != "pdf_bytes"}, ensure_ascii=False)
    lecture_id = db.execute("""
        INSERT INTO lectures(owner,fingerprint,course,session,payload) VALUES(?,?,?,?,?)
        ON CONFLICT(owner,fingerprint) DO UPDATE SET payload=excluded.payload RETURNING id
    """, (user, fingerprint, lecture["course"], lecture["session"], payload)).fetchone()["id"]
    if lecture.get("pdf_bytes"):
        db.execute("INSERT INTO pdf_sources VALUES (?,?) ON CONFLICT(lecture) DO UPDATE SET content=excluded.content",
                   (lecture_id, lecture["pdf_bytes"]))
    from workspace_db import set_details
    set_details(db, lecture_id, lecture)
    return lecture_id


def list_lectures(user):
    with database() as db:
        return db.execute("SELECT id,course,session FROM lectures WHERE owner=? ORDER BY id DESC", (user,)).fetchall()


def delete_lecture(user, lecture_id):
    if postgres_enabled():
        from cloud_jobs import delete_cloud_lecture
        delete_cloud_lecture(user, lecture_id)
        return
    with database() as db:
        owned = db.execute("SELECT id FROM lectures WHERE id=? AND owner=?", (lecture_id, user)).fetchone()
        if owned:
            db.execute("DELETE FROM quiz_runs WHERE owner=? AND id IN (SELECT run FROM quiz_sources WHERE lecture=?)",
                       (user, lecture_id))
            db.execute("DELETE FROM attempts WHERE lecture=?", (lecture_id,))
            db.execute("DELETE FROM pdf_sources WHERE lecture=?", (lecture_id,))
            db.execute("DELETE FROM lectures WHERE id=?", (lecture_id,))


def load_lecture(user, lecture_id):
    with database() as db:
        row = db.execute("SELECT payload FROM lectures WHERE owner=? AND id=?", (user, lecture_id)).fetchone()
        if not row:
            return None
        lecture = json.loads(row["payload"])
        if lecture.get("job_id") and lecture["material"].lower().endswith(".pdf"):
            from cloud_jobs import read_source
            lecture["pdf_bytes"] = read_source(lecture["job_id"], "material")
            return lecture
        pdf = db.execute("SELECT content FROM pdf_sources WHERE lecture=?", (lecture_id,)).fetchone()
        if pdf:
            lecture["pdf_bytes"] = pdf["content"]
        return lecture


def record_attempt(user, lecture_id, question, answer, score, feedback):
    with database() as db:
        saved = db.execute("""
            INSERT INTO attempts(lecture,question,answer,score,feedback)
            SELECT id,?,?,?,? FROM lectures WHERE id=? AND owner=?
        """, (json.dumps(question, ensure_ascii=False), answer, score, feedback, lecture_id, user))
        if not saved.rowcount:
            raise ValueError("내 자료함에서 강의를 다시 열어 주세요.")


def history(user):
    with database() as db:
        rows = db.execute("""
            SELECT a.*, l.course,l.session,m.day,COALESCE(m.reviewed,0) AS reviewed FROM attempts a
            JOIN lectures l ON a.lecture=l.id LEFT JOIN attempt_meta m ON m.attempt=a.id
            WHERE l.owner=? ORDER BY a.id DESC
        """, (user,)).fetchall()
        return [dict(row) | {"question": json.loads(row["question"])} for row in rows]
