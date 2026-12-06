import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from analysis.study import generate_recording_explanation, generate_unit, grade, local_questions, study_units
from storage import library_db as db
from storage import workspace_db as records
from views.scr08_quiz import submit_quiz
from views.study_ui import evaluate


class StudyFlowTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {
            "LECTURE_DATABASE_URL": "",
            "LECTURE_DB_PATH": str(Path(folder) / "test.sqlite3"),
        }))
        self.lecture = {
            "course": "자료구조", "session": "1주차", "material": "자료.pdf", "transcript": "강의.txt",
            "pages": ["스택\n나중에 넣은 항목을 먼저 꺼냅니다.", "큐\n먼저 넣은 항목을 먼저 꺼냅니다."],
            "paragraphs": ["스택의 순서가 중요합니다."], "matches": [(1, 0.9)]
        }

    def store_lecture(self, user, **extra):
        with db.database() as conn:
            return db.persist_lecture(conn, user, self.lecture | extra, fingerprint="test-lecture")

    def test_account_scope_and_quiz_submission(self):
        owner = db.authenticate("학생A", "local-demo-A", True)
        other = db.authenticate("학생B", "local-demo-B", True)
        lecture_id = self.store_lecture(owner)
        self.assertEqual(lecture_id, self.store_lecture(owner))
        self.assertIsNone(db.load_lecture(other, lecture_id))
        units = study_units(self.lecture)
        question = local_questions(units[0], units)[0] | {"lecture": lecture_id}
        with self.assertRaises(ValueError):
            records.new_quiz(other, [question])
        run = records.new_quiz(owner, [question, question])
        body, _ = records.quiz_run(owner, run)
        for index, answer in enumerate(["큐", "스택"]):
            score, feedback = grade(question, answer, None)
            body["answers"][str(index)] = answer
            body["results"].append({"score": score, "feedback": feedback})
        records.finish(owner, run, body)
        self.assertEqual([r["score"] for r in db.history(owner)], [1, 0])
        self.assertEqual(db.history(other), [])

    def test_ai_questions_require_real_evidence(self):
        unit = study_units(self.lecture)[0]
        questions = local_questions(unit, study_units(self.lecture))
        questions[0]["options"] = ["스택", "큐", "트리", "그래프"]
        response = {"summary": "스택을 복습합니다.", "questions": questions,
                    "keywords": [{"term":"스택", "definition":"후입선출 자료구조", "importance":"높음"}]}
        with patch("analysis.study.ask_model", return_value=response):
            questions[0]["source"] = self.lecture["paragraphs"][0]
            result = generate_unit(self.lecture, unit)
            self.assertEqual(result["keywords"][0]["mentions"], 1)
            self.assertEqual(result["questions"][0]["citation"], "녹취 문단 1")
            questions[0]["source"] = "원문에 없는 내용"
            with self.assertRaises(ValueError):
                generate_unit(self.lecture, unit)

    def test_ai_essay_submission_is_saved_when_model_is_unconfigured(self):
        owner = db.authenticate("학생A", "local-demo-A", True)
        lecture_id = self.store_lecture(owner)
        question = {"kind": "서술형", "engine": "Azure OpenAI", "lecture": lecture_id}
        answer = "나중에 넣은 데이터를 먼저 꺼냅니다."
        run = records.new_quiz(owner, [question])
        body, _ = records.quiz_run(owner, run)
        body["answers"]["0"] = answer

        with (
            patch.dict(os.environ, {"AZURE_OPENAI_ENDPOINT": "", "AZURE_OPENAI_API_KEY": ""}),
            patch("analysis.study.requests.post") as post,
            patch("views.scr08_quiz.st.spinner"),
            patch("views.scr08_quiz.user", return_value=owner),
            patch("views.scr08_quiz.go") as go,
        ):
            submit_quiz(run, body)
            post.assert_not_called()
            go.assert_called_once_with("result")

        saved, status = records.quiz_run(owner, run)
        self.assertEqual(status, "done")
        self.assertEqual(saved["answers"]["0"], answer)
        self.assertIsNone(saved["results"][0]["score"])
        self.assertEqual(db.history(owner), [])

        with patch("analysis.study.ask_model", return_value={"score": 2, "feedback": "순서가 정확합니다."}):
            saved["results"][0] = evaluate(question, answer)
        records.finish(owner, run, saved, retry_index=0)
        records.finish(owner, run, saved, retry_index=0)
        self.assertEqual([r["score"] for r in db.history(owner)], [1])

    @patch("analysis.study.ask_model")
    def test_recording_explanation_uses_only_verified_linked_transcript_quotes(self, ask):
        linked = [(1, "스택의 순서가 중요합니다."), (4, "접시를 쌓을 때와 같은 방식입니다.")]
        response = {
            "explanation": "접시를 쌓는 예시로 스택의 순서를 설명했다.",
            "evidence": [{"paragraph": 4, "quote": "접시를 쌓을 때"}, {"paragraph": 1, "quote": "순서가 중요합니다"}],
        }
        ask.return_value = response
        self.assertEqual(generate_recording_explanation(linked), {
            "text": response["explanation"], "paragraphs": [1, 4],
        })
        self.assertEqual(set(ask.call_args.args[1]), {"녹취"})
        for invalid in ({"paragraph": 2, "quote": "접시를 쌓을 때"}, {"paragraph": 1, "quote": "접시를 쌓을 때"}):
            with self.subTest(invalid=invalid):
                response["evidence"] = [invalid]
                self.assertIsNone(generate_recording_explanation(linked))

    def test_saved_pdf_preview_is_scoped_to_the_owner(self):
        user = db.authenticate("독자", "test-password", True)
        other = db.authenticate("다른독자", "test-password", True)
        lecture_id = self.store_lecture(user)
        self.assertNotIn("pdf_bytes", db.load_lecture(user, lecture_id))
        raw = (Path(__file__).resolve().parents[1] / "examples" / "storage.pdf").read_bytes()
        self.assertEqual(lecture_id, self.store_lecture(user, pdf_bytes=raw))
        self.assertEqual(db.load_lecture(user, lecture_id)["pdf_bytes"], raw)
        self.assertIsNone(db.load_lecture(other, lecture_id))
        db.delete_lecture(other, lecture_id)
        self.assertEqual(db.load_lecture(user, lecture_id)["pdf_bytes"], raw)
        db.delete_lecture(user, lecture_id)
        self.assertIsNone(db.load_lecture(user, lecture_id))
