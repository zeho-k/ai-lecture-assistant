from uuid import UUID

import azure.functions as func

from cloud_analysis import advance
from library_db import postgres_connection

app = func.FunctionApp()


@app.queue_trigger(arg_name="message", queue_name="lecture-analysis", connection="LECTURE_STORAGE")
def analyze_lecture(message: func.QueueMessage):
    job_id = UUID(message.get_body().decode())
    try:
        advance(job_id)
    except Exception as exc:
        reason = str(exc) if isinstance(exc, ValueError) else "저장소 또는 AI 서비스 연결에 실패했습니다."
        with postgres_connection() as conn:
            conn.execute("UPDATE analysis_jobs SET error_message=%s WHERE id=%s", (reason[:500],job_id))
        raise


@app.queue_trigger(arg_name="message", queue_name="lecture-analysis-poison", connection="LECTURE_STORAGE")
def mark_failed(message: func.QueueMessage):
    job_id = UUID(message.get_body().decode())
    with postgres_connection() as conn:
        conn.execute("UPDATE analysis_jobs SET status='failed' WHERE id=%s AND status IN ('queued','working')",
                     (job_id,))
