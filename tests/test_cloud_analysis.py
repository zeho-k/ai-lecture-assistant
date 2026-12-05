import json
import os
import unittest
from contextlib import nullcontext
from unittest.mock import Mock, patch

from analysis.cloud_analysis import (
    LECTURE_SUMMARY_VERSION, MATCHING_VERSION, advance, match_next, read_pages, rechunk_transcript, summarize_transcript_next,
)
from analysis.materials import TRANSCRIPT_CHUNK_LIMIT, collect_transcript, extract_transcript, pack_transcripts
from analysis.study import study_units


class TranscriptMatchTests(unittest.TestCase):
    @patch("analysis.cloud_analysis.ask_model")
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
        self.assertEqual(preview["match_reasons"], [None, "후보 밖 페이지", "교재 인용 불일치"])
        self.assertEqual(preview["generated"], {"2": {"summary": "preserve"}})
        self.assertEqual(preview["matching_version"], MATCHING_VERSION)

    @patch("analysis.cloud_analysis.ask_model")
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
        self.assertEqual(preview["match_reasons"], ["후보 페이지 없음"] * 7)
        self.assertNotIn("match_progress", preview)
        ask.assert_not_called()

    @patch("analysis.cloud_analysis.ask_model")
    def test_previous_page_and_diagnostic_offsets_on_resume(self, ask):
        conn = Mock()
        conn.execute.return_value.fetchall.return_value = [
            {"paragraph": n, "page": 1, "score": 0.25} for n in (2, 3)
        ]
        ask.return_value = {"matches": [
            {"paragraph": 2, "page": None},
            {"paragraph": 3, "page": 1, "page_quote": "alternate action", "transcript_quote": "없는 녹취"},
        ]}
        preview = {
            "pages": ["An alternate action."], "paragraphs": ["첫 설명", "보충 설명", "마지막 설명"],
            "match_progress": [(1, 0.26)], "generated": {},
        }
        match_next(conn, "job", preview)
        self.assertEqual(ask.call_args.args[1]["직전 문단의 연결 페이지"], 1)
        self.assertEqual(preview["match_reasons"], [None, "모델이 연결하지 않음", "녹취 인용 불일치"])

    @patch("analysis.cloud_analysis.ask_model")
    def test_new_recording_can_return_to_an_earlier_page(self, ask):
        name, raw = pack_transcripts([
            ("1.txt", "큐는 선입선출입니다.".encode()),
            ("2.txt", "스택은 후입선출입니다.".encode("cp949")),
            ("3.txt", "큐를 복습합니다.".encode("utf-16")),
        ])
        preview = {"pages": ["스택 후입선출", "큐 선입선출"], "generated": {}}
        preview.update(collect_transcript(name, raw))
        conn = Mock()
        expected_pages = (2, 1, 2)
        conn.execute.return_value.fetchall.side_effect = [
            [{"paragraph": number, "page": page, "score": 0.8}]
            for number, page in enumerate(expected_pages, 1)
        ]
        ask.side_effect = [{"matches": [{"paragraph": number, "page": page,
                            "page_quote": preview["pages"][page - 1],
                            "transcript_quote": preview["paragraphs"][number - 1]}]}
                           for number, page in enumerate(expected_pages, 1)]
        for number in range(1, 4):
            match_next(conn, "job", preview)
            self.assertEqual(conn.execute.call_args.args[1], ("job", number, number))
            self.assertIsNone(ask.call_args.args[1]["직전 문단의 연결 페이지"])

        self.assertEqual(preview["recording_refs"], [(0, 1), (1, 1), (2, 1)])
        self.assertEqual(preview["recording_files"], ["1.txt", "2.txt", "3.txt"])
        self.assertEqual([p for p, _ in preview["matches"]], list(expected_pages))
        self.assertEqual([n for n, _ in study_units(preview)[1]["linked"]], [1, 3])


class TranscriptSplitTests(unittest.TestCase):
    def test_long_transcript_blocks_split_in_order_without_losing_words(self):
        sentences = " ".join(f"{n}번째 설명입니다." for n in range(120))
        words = " ".join(f"단어{n}" for n in range(400))
        for original in (sentences, words):
            with self.subTest(original=original[:15]):
                chunks = extract_transcript(f"첫 문단\r\n\r\n{original}".encode())
                self.assertEqual(chunks[0], "첫 문단")
                self.assertGreater(len(chunks), 2)
                self.assertTrue(all(len(chunk) <= TRANSCRIPT_CHUNK_LIMIT for chunk in chunks))
                self.assertEqual(" ".join(chunks[1:]), original)

    def test_rechunking_old_lecture_invalidates_only_its_derived_transcript_data(self):
        conn = Mock()
        original = "가" * (TRANSCRIPT_CHUNK_LIMIT + 1)
        preview = {
            "paragraphs": [original], "pages": ["교재"],
            "previous_matches": [(1, 0.2)], "match_reasons": [None],
            "generated": {"1": {"summary": "예전 요약"}}, "summary_version": LECTURE_SUMMARY_VERSION,
        }
        rechunk_transcript(conn, "job", preview)
        self.assertEqual(preview, {
            "paragraphs": [original[:-1], "가"], "pages": ["교재"], "generated": {},
        })
        conn.execute.assert_called_once_with("DELETE FROM chunks WHERE job=%s AND kind='transcript'", ("job",))
        rechunk_transcript(conn, "job", preview)
        conn.execute.assert_called_once()


class LectureSummaryTests(unittest.TestCase):
    @patch("analysis.cloud_analysis.enqueue")
    @patch("analysis.cloud_analysis.generate_recording_explanation")
    @patch("analysis.cloud_analysis.postgres_connection")
    def test_completed_lecture_can_add_explanation_without_regenerating_other_content(self, connect, explain, enqueue):
        conn = Mock()
        connect.return_value = nullcontext(conn)
        saved = {
            "pages": ["스택\n후입선출"], "paragraphs": ["접시를 쌓는 것과 같습니다."], "matches": [(1, 0.3)],
            "matching_version": MATCHING_VERSION, "summary_version": LECTURE_SUMMARY_VERSION,
            "lecture_summary": "기존 전체 요약", "generated": {"1": {"summary": "기존 교재 요약"}},
        }
        conn.execute.side_effect = [
            Mock(**{"fetchone.return_value": {"status": "done", "preview": None, "lecture": 8, "owner": 1}}),
            Mock(**{"fetchone.return_value": {"payload": json.dumps(saved)}}),
            Mock(),
        ]
        note = {"text": "접시를 쌓는 예로 설명합니다.", "paragraphs": [1]}
        explain.return_value = note
        advance("job", rematch=True)
        explain.assert_called_once_with([(1, saved["paragraphs"][0])])
        args = conn.execute.call_args.args[1]
        self.assertEqual(args[0], "done")
        self.assertEqual(args[1].obj["recorded_explanations"], {"1": note})
        self.assertEqual(args[1].obj["lecture_summary"], saved["lecture_summary"])
        self.assertEqual(args[1].obj["generated"], saved["generated"])
        enqueue.assert_called_once_with("job")

    @patch("analysis.cloud_analysis.TRANSCRIPT_WINDOW", 8)
    @patch("analysis.cloud_analysis.ask_model")
    def test_transcript_summary_reads_original_order_including_unmatched_notes(self, ask):
        ask.side_effect = [{"summary": "앞부분 노트"}, {"summary": "완성된 강의 노트"}]
        preview = {
            "pages": ["교재 첫 쪽", "교재 둘째 쪽"],
            "paragraphs": ["앞부분", "교재 없는 예시", "시험 강조"],
            "matches": [(2, 0.2), (None, 0.1), (1, 0.3)],
            "recording_refs": [(0, 1), (0, 2), (1, 1)],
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
        self.assertEqual([item["수업 녹취 파일 순서"] for item in excerpts], [1, 1, 1, 2])
        self.assertIsNone(excerpts[1]["관련 교재 위치"])
        self.assertEqual("".join(item["녹취"] for item in excerpts), "".join(preview["paragraphs"]))
        self.assertEqual(preview["lecture_summary"], "완성된 강의 노트")
        self.assertEqual(preview["summary_version"], LECTURE_SUMMARY_VERSION)
        self.assertNotIn("summary_progress", preview)


class ScanTests(unittest.TestCase):
    @patch.dict(os.environ, {"DOCUMENT_INTELLIGENCE_ENDPOINT": "https://ocr.example",
                             "DOCUMENT_INTELLIGENCE_KEY": "test"})
    @patch("analysis.cloud_analysis.time.sleep")
    @patch("analysis.cloud_analysis.requests.get")
    @patch("analysis.cloud_analysis.requests.post")
    @patch("analysis.cloud_analysis.extract_material")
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
