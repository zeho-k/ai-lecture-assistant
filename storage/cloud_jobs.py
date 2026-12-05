"""Storage and PostgreSQL integration shared by the web app and queue worker."""
import hashlib
import json
import os
import uuid

from azure.core.exceptions import ResourceNotFoundError
from azure.storage.blob import BlobServiceClient
from azure.storage.queue import QueueClient, TextBase64EncodePolicy

from storage.library_db import postgres_connection


def source_blob(job_id, kind):
    service = BlobServiceClient.from_connection_string(os.environ["LECTURE_STORAGE"])
    return service.get_blob_client("lecture-sources", f"{job_id}/{kind}")


def read_source(job_id, kind):
    return source_blob(job_id, kind).download_blob().readall()


def enqueue(job_id):
    queue = QueueClient.from_connection_string(os.environ["LECTURE_STORAGE"], "lecture-analysis",
                                              message_encode_policy=TextBase64EncodePolicy())
    queue.send_message(str(job_id))


def submit(user, course, session, material, transcript, raw, notes, file_count=1):
    signature = [course, session, material, transcript,
                 hashlib.sha256(raw).hexdigest(), hashlib.sha256(notes).hexdigest()]
    fingerprint = hashlib.sha256(json.dumps(signature).encode()).hexdigest()
    with postgres_connection() as conn:
        # Reserve the daily slot and identity before uploading. A retry reuses both.
        conn.execute("SELECT id FROM users WHERE id=%s FOR UPDATE", (user,))
        prior = conn.execute("SELECT id FROM analysis_jobs WHERE owner=%s AND fingerprint=%s",
                             (user, fingerprint)).fetchone()
        if prior:
            job_id = prior["id"]
        else:
            count = conn.execute("SELECT COUNT(*) AS n FROM analysis_usage WHERE owner=%s "
                                 "AND submitted_at >= now() - interval '24 hours'", (user,)).fetchone()["n"]
            if count >= int(os.getenv("LECTURE_DAILY_LIMIT", "5")):
                raise ValueError("최근 24시간의 분석 횟수를 모두 사용했습니다. 기존 자료는 다시 열 수 있습니다.")
            job_id = uuid.uuid4()
            conn.execute("INSERT INTO analysis_jobs(id,owner,fingerprint,course,session,material,transcript,file_count) "
                         "VALUES(%s,%s,%s,%s,%s,%s,%s,%s)",
                         (job_id, user, fingerprint, course, session, material, transcript,file_count))
            conn.execute("INSERT INTO analysis_usage(job,owner) VALUES(%s,%s)", (job_id, user))

    with postgres_connection() as conn:
        job = conn.execute("SELECT status,lecture FROM analysis_jobs WHERE id=%s FOR UPDATE", (job_id,)).fetchone()
        if not job:
            raise ValueError("등록이 취소되었습니다. 자료를 다시 올려 주세요.")
        if job["status"] == "done":
            return job["lecture"]
        written = []
        try:
            if job["status"] == "uploading":
                for kind, content in [("material", raw), ("transcript", notes)]:
                    if content:
                        blob = source_blob(job_id, kind)
                        written.append(blob)
                        blob.upload_blob(content, overwrite=True)
            if job["status"] in ("uploading", "failed"):
                conn.execute("UPDATE analysis_jobs SET status='queued',error_message=NULL WHERE id=%s", (job_id,))
                enqueue(job_id)
        except Exception:
            for blob in written:
                try:
                    blob.delete_blob()
                except ResourceNotFoundError:
                    pass
            if job["status"] == "uploading":
                conn.execute("DELETE FROM analysis_jobs WHERE id=%s", (job_id,))
                conn.execute("DELETE FROM analysis_usage WHERE job=%s", (job_id,))
                conn.commit()
            raise
    return None


def pending_jobs(user):
    with postgres_connection() as conn:
        return conn.execute("SELECT id,course,session,status,material,transcript,created_at,error_message,file_count FROM analysis_jobs WHERE owner=%s "
                            "AND status <> 'done' ORDER BY created_at DESC", (user,)).fetchall()


def delete_cloud_lecture(user, lecture_id=None, job_id=None):
    with postgres_connection() as conn:
        if job_id is not None:
            job = conn.execute("SELECT id,lecture FROM analysis_jobs WHERE owner=%s AND id=%s FOR UPDATE",
                               (user, job_id)).fetchone()
        else:
            job = conn.execute("SELECT id,lecture FROM analysis_jobs WHERE owner=%s AND lecture=%s FOR UPDATE",
                               (user, lecture_id)).fetchone()
        if job:
            lecture_id = job["lecture"]
            container = BlobServiceClient.from_connection_string(os.environ["LECTURE_STORAGE"]).get_container_client("lecture-sources")
            for blob in container.list_blobs(name_starts_with=f"{job['id']}/pages/"):
                container.delete_blob(blob.name)
            for kind in ("material", "transcript"):
                try:
                    source_blob(job["id"], kind).delete_blob()
                except ResourceNotFoundError:
                    pass
            conn.execute("DELETE FROM analysis_jobs WHERE id=%s", (job["id"],))
        conn.execute("DELETE FROM quiz_runs WHERE owner=%s AND id IN (SELECT run FROM quiz_sources WHERE lecture=%s)",
                     (user, lecture_id))
        conn.execute("DELETE FROM lectures WHERE id=%s AND owner=%s", (lecture_id, user))


def retry(user, job_id):
    with postgres_connection() as conn:
        row = conn.execute("UPDATE analysis_jobs SET status='queued',error_message=NULL "
                           "WHERE owner=%s AND id=%s AND status='failed' RETURNING id", (user, job_id)).fetchone()
        if row:
            enqueue(job_id)
