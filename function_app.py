from uuid import UUID

import azure.functions as func

from analysis.cloud_analysis import advance
from storage.library_db import postgres_connection

app = func.FunctionApp()


def parse_job(message):
    body = message.get_body().decode()
    return UUID(body.removeprefix("rematch:")), body.startswith("rematch:")


@app.queue_trigger(arg_name="message", queue_name="lecture-analysis", connection="LECTURE_STORAGE")
def analyze_lecture(message: func.QueueMessage):
    job_id, rematch = parse_job(message)
    try:
        advance(job_id, rematch=rematch)
    except Exception as exc:
        reason = str(exc) if isinstance(exc, ValueError) else "저장소 또는 AI 서비스 연결에 실패했습니다."
        with postgres_connection() as conn:
            conn.execute("UPDATE analysis_jobs SET error_message=%s WHERE id=%s", (reason[:500],job_id))
        raise


@app.queue_trigger(arg_name="message", queue_name="lecture-analysis-poison", connection="LECTURE_STORAGE")
def mark_failed(message: func.QueueMessage):
    job_id, _ = parse_job(message)
    with postgres_connection() as conn:
        conn.execute("UPDATE analysis_jobs SET "
                     "status=CASE WHEN status='done' THEN 'done' ELSE 'failed' END, "
                     "preview=CASE WHEN status='done' THEN NULL ELSE preview END "
                     "WHERE id=%s AND (status IN ('queued','working') OR (status='done' AND preview IS NOT NULL))",
                     (job_id,))
