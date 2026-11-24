import os
import unittest
from unittest.mock import patch

from cloud_analysis import read_pages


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
