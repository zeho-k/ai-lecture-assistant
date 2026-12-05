import re
import json
from zipfile import ZipFile, ZipInfo
from io import BytesIO
from pathlib import Path
from threading import Lock

import pypdfium2 as pdfium
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pypdf import PdfReader


TRANSCRIPT_CHUNK_LIMIT = 600
TRANSCRIPT_SENTENCE_BREAK = re.compile(r"(?<=[.!?。…])\s+|\n")
MATERIAL_BUNDLE_NAME = "materials.lecture"
TRANSCRIPT_BUNDLE_NAME = "recordings.lecture"


def _pack_files(files, bundle_name):
    if len(files) == 1:
        return files[0]
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        archive.writestr(ZipInfo("names.json"), json.dumps([name for name, _ in files]))
        for index, (_, raw) in enumerate(files):
            archive.writestr(ZipInfo(str(index)), raw)
    return bundle_name, stream.getvalue()


def _unpack_files(name, raw, bundle_name):
    if name != bundle_name:
        yield name, raw
        return
    with ZipFile(BytesIO(raw)) as archive:
        for i, filename in enumerate(json.loads(archive.read("names.json"))):
            yield filename, archive.read(str(i))


def pack_materials(files):
    return _pack_files(files, MATERIAL_BUNDLE_NAME)


def pack_transcripts(files):
    return _pack_files(files, TRANSCRIPT_BUNDLE_NAME) if files else ("", b"")


def collect_pages(name, raw, extract, on_pdf=None):
    pages, refs, files = [], [], []
    for filename, content in _unpack_files(name, raw, MATERIAL_BUNDLE_NAME):
        file_index = len(files)
        files.append(filename)
        try:
            texts = extract(filename, content)
        except ValueError as exc:
            raise ValueError(f"{filename} · {exc}") from exc
        for n, body in enumerate(texts, 1):
            pages.append(body)
            refs.append((file_index, n))
            if on_pdf and filename.lower().endswith(".pdf"):
                on_pdf(content, n, len(pages))
    return {"pages":pages, "refs":refs, "files":files}


def slide_text(shapes):
    for shape in shapes:
        if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
            yield from slide_text(shape.shapes)
        elif shape.has_table:
            for row in shape.table.rows:
                yield " | ".join(cell.text for cell in row.cells if not cell.is_spanned)
        elif shape.has_text_frame:
            yield shape.text


def extract_material(name: str, data: bytes) -> list[str]:
    extension = Path(name).suffix.lower()
    if extension not in {".pdf", ".pptx"}:
        raise ValueError("교재는 PDF 또는 PPTX 파일을 선택해 주세요.")
    try:
        if extension == ".pdf":
            reader = PdfReader(BytesIO(data))
            if reader.is_encrypted and not reader.decrypt(""):
                raise PermissionError
            pages = [(page.extract_text() or "").strip() for page in reader.pages]
        else:
            slides = Presentation(BytesIO(data)).slides
            pages = ["\n".join(slide_text(slide.shapes)).strip() for slide in slides]
    except PermissionError as exc:
        raise ValueError("암호를 해제한 PDF를 올려 주세요.") from exc
    except Exception as exc:
        raise ValueError("교재를 열 수 없습니다. 원본 파일이 정상적으로 열리는지 확인해 주세요.") from exc
    if not pages:
        raise ValueError("교재에 페이지나 슬라이드가 없습니다.")
    return pages


def extract_transcript(data: bytes) -> list[str]:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        encodings = ("utf-16",)
    else:
        encodings = ("utf-8-sig", "cp949")
    for encoding in encodings:
        try:
            text = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ValueError("녹취를 UTF-8 텍스트 파일로 저장한 뒤 다시 올려 주세요.")
    if "\x00" in text:
        raise ValueError("녹취를 UTF-8 텍스트 파일로 저장한 뒤 다시 올려 주세요.")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    paragraphs = [chunk for part in re.split(r"\n[ \t]*\n+", text) for chunk in split_long_paragraph(part)]
    if not paragraphs:
        raise ValueError("녹취 파일에 텍스트가 없습니다.")
    return paragraphs


def collect_transcript(name, raw):
    paragraphs, refs, files = [], [], []
    if name:
        for filename, content in _unpack_files(name, raw, TRANSCRIPT_BUNDLE_NAME):
            try:
                chunks = extract_transcript(content)
            except ValueError as exc:
                raise ValueError(f"{filename} · {exc}") from exc
            refs.extend((len(files), number) for number in range(1, len(chunks) + 1))
            files.append(filename)
            paragraphs.extend(chunks)
    return {"paragraphs": paragraphs, "recording_refs": refs, "recording_files": files}


def split_long_paragraph(paragraph):
    paragraph = paragraph.strip()
    while len(paragraph) > TRANSCRIPT_CHUNK_LIMIT:
        window = paragraph[:TRANSCRIPT_CHUNK_LIMIT + 1]
        boundary = max((match.start() for match in TRANSCRIPT_SENTENCE_BREAK.finditer(window)), default=0)
        if not boundary:
            boundary = max((i for i, char in enumerate(window) if char.isspace()), default=0)
        boundary = boundary or TRANSCRIPT_CHUNK_LIMIT
        yield paragraph[:boundary].rstrip()
        paragraph = paragraph[boundary:].lstrip()
    if paragraph:
        yield paragraph


_pdf_lock = Lock()


def render_page(raw, index):
    # PDFium requires serialized calls across Streamlit sessions.
    with _pdf_lock, pdfium.PdfDocument(raw) as doc:
        page = doc[index]
        try:
            scale = min(2, 1250 / max(page.get_size()))
            bitmap = page.render(scale=scale)
            try:
                output = BytesIO()
                bitmap.to_pil().save(output, format="PNG")
                return output.getvalue()
            finally:
                bitmap.close()
        finally:
            page.close()
