import os
import unittest
from unittest.mock import Mock, patch

from cloud_analysis import LECTURE_SUMMARY_VERSION, MATCHING_VERSION, match_next, read_pages, summarize_transcript_next


class TranscriptMatchTests(unittest.TestCase):
    @patch("cloud_analysis.ask_model")
    def test_low_score_bilingual_match_requires_quotes_and_listed_page(self, ask):
        conn = Mock()
        conn.execute.return_value.fetchall.return_value = [
            {"paragraph": n, "page": 1, "score": 0.26} for n in (1, 2, 3)
        ]
        ask.return_value = {"matches": [
            {"paragraph": 1, "page": 1, "page_quote": "starts the use case",
             "transcript_quote": "시나리오를 시작하는 주체에요"},
            {"paragraph": 2, "page": 2, "page_quote": "alternate action",
             "transcript_quote": "대체 흐름도 있습니다"},
            {"paragraph": 3, "page": 1, "page_quote": "invented text",
             "transcript_quote": "액터가 시나리오를 시작해요"},
        ]}
        preview = {
            "pages": ["Primary actor\nThe actor starts the use case.", "An alternate action."],
            "paragraphs": ["액터가 시나리오를 시작하는 주체에요.", "대체 흐름도 있습니다.", "액터가 시나리오를 시작해요."],
            "previous_matches": [(None, 0.26)] * 3,
            "generated": {"1": {"summary": "old"}, "2": {"summary": "preserve"}},
        }
        match_next(conn, "job", preview)
        self.assertEqual(preview["matches"], [(1, 0.26), (None, 0.26), (None, 0.26)])
        self.assertEqual(preview["generated"], {"2": {"summary": "preserve"}})
        self.assertEqual(preview["matching_version"], MATCHING_VERSION)

    @patch("cloud_analysis.ask_model")
    def test_matching_resumes_at_next_batch_and_preserves_unmatched_paragraphs(self, ask):
        conn = Mock()
        conn.execute.return_value.fetchall.return_value = []
        preview = {"pages": ["Course page"], "paragraphs": ["보충 설명"] * 7, "generated": {}}
        match_next(conn, "job", preview)
        self.assertEqual(preview["match_progress"], [(None, None)] * 6)
        self.assertNotIn("matches", preview)
        match_next(conn, "job", preview)
        self.assertEqual(conn.execute.call_args.args[1], ("job", 7, 7))
        self.assertEqual(preview["matches"], [(None, None)] * 7)
        self.assertNotIn("match_progress", preview)
        ask.assert_not_called()


class LectureSummaryTests(unittest.TestCase):
    @patch("cloud_analysis.TRANSCRIPT_WINDOW", 8)
    @patch("cloud_analysis.ask_model")
    def test_transcript_summary_reads_original_order_including_unmatched_notes(self, ask):
        ask.side_effect = [{"summary": "앞부분 노트"}, {"summary": "완성된 강의 노트"}]
        preview = {
            "pages": ["교재 첫 쪽", "교재 둘째 쪽"],
            "paragraphs": ["앞부분", "교재 없는 예시", "시험 강조"],
            "matches": [(2, 0.2), (None, 0.1), (1, 0.3)],
        }
        summarize_transcript_next(preview)
        self.assertIn("summary_progress", preview)
        self.assertNotIn("lecture_summary", preview)
        summarize_transcript_next(preview)

        first, second = [call.args[1] for call in ask.call_args_list]
        self.assertEqual(second["이전 노트"], "앞부분 노트")
        self.assertEqual(first["관련 교재 발췌"], {2: "교재 둘째 쪽"})
        self.assertEqual(second["관련 교재 발췌"], {1: "교재 첫 쪽"})
        excerpts = first["다음 녹취"] + second["다음 녹취"]
        self.assertEqual([item["문단"] for item in excerpts], [1, 2, 2, 3])
        self.assertIsNone(excerpts[1]["관련 교재 위치"])
        self.assertEqual("".join(item["녹취"] for item in excerpts), "".join(preview["paragraphs"]))
        self.assertEqual(preview["lecture_summary"], "완성된 강의 노트")
        self.assertEqual(preview["summary_version"], LECTURE_SUMMARY_VERSION)
        self.assertNotIn("summary_progress", preview)


class ScanTests(unittest.TestCase):
    @patch.dict(os.environ, {"DOCUMENT_INTELLIGENCE_ENDPOINT": "https://ocr.example",
                             "DOCUMENT_INTELLIGENCE_KEY": "test"})
    @patch("cloud_analysis.time.sleep")
    @patch("cloud_analysis.requests.get")
    @patch("cloud_analysis.requests.post")
    @patch("cloud_analysis.extract_material")
    def test_only_empty_pdf_pages_are_sent_for_recognition(self, extract, post, get, sleep):
        extract.return_value = ["교재 1쪽", "", "교재 3쪽"]
        post.return_value.headers = {"Operation-Location": "https://ocr.example/result/1"}
        get.return_value.json.return_value = {"status": "succeeded", "analyzeResult": {
            "pages": [{"pageNumber": 2, "lines": [{"content": "읽은 글자"}]}]}}
        self.assertEqual(read_pages("slides.pdf", b"test"), ["교재 1쪽", "읽은 글자", "교재 3쪽"])
        self.assertEqual(post.call_args.kwargs["params"]["pages"], "2")
        extract.return_value = ["이미 텍스트가 있습니다."]
        self.assertEqual(read_pages("slides.pdf", b"test"), extract.return_value)
        post.assert_called_once()
