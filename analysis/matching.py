from pathlib import Path

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer
from analysis.matching_rules import select_match, transcript_for_matching


MODEL_DIR = Path(__file__).resolve().parents[1] / "models" / "minilm"


class LectureMatcher:
    def __init__(self):
        weights = MODEL_DIR / "onnx" / "model_int8.onnx"
        vocab = MODEL_DIR / "tokenizer.json"
        if not (weights.is_file() and vocab.is_file()):
            raise FileNotFoundError("README의 로컬 모델 설치 명령을 실행해 주세요.")
        self.tokenizer = Tokenizer.from_file(str(vocab))
        self.tokenizer.no_padding()
        self.tokenizer.enable_truncation(max_length=128)
        settings = ort.SessionOptions()
        settings.intra_op_num_threads = 2
        self.model = ort.InferenceSession(str(weights), settings, providers=["CPUExecutionProvider"])

    def embed(self, text):
        encoded = self.tokenizer.encode(text)
        windows = [encoded, *encoded.overflowing]
        pooled = None
        for start in range(0, len(windows), 8):
            batch = windows[start:start + 8]
            width = max(len(window.ids) for window in batch)
            ids = np.zeros((len(batch), width), dtype=np.int64)
            mask = np.zeros_like(ids)
            for row, window in enumerate(batch):
                length = len(window.ids)
                ids[row, :length] = window.ids
                mask[row, :length] = 1
            inputs = {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)}
            states = self.model.run(None, {i.name: inputs[i.name] for i in self.model.get_inputs()})[0]
            total = (states * mask[:, :, None]).sum(axis=(0, 1))
            pooled = total if pooled is None else pooled + total
        return pooled / max(np.linalg.norm(pooled), 1e-12)

    def match(self, pages, paragraphs):
        page_numbers = [n for n, page in enumerate(pages, 1) if page.strip()]
        if not page_numbers:
            return [(None, None) for _ in paragraphs]
        vectors = np.stack([self.embed(pages[n - 1]) for n in page_numbers])
        matches = []
        for paragraph in paragraphs:
            comparison = transcript_for_matching(paragraph)
            similarities = vectors @ self.embed(comparison)
            ranked = np.argsort(-similarities, kind="stable")[:2]
            matches.append(select_match([(page_numbers[i], float(similarities[i])) for i in ranked]))
        return matches
