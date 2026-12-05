# AI 강의자료·강의 녹음 통합 요약 및 시험 대비 웹 플랫폼

강의 교재와 전사된 녹취를 연결해 대학생의 시험 준비를 돕는 클라우드 응용SW개발 개인 프로젝트입니다.

## 사용 순서

1. 첫 화면에서 아이디와 비밀번호로 회원가입한 뒤 로그인합니다. 이메일로 가입했던 계정은 기존 이메일 주소를 아이디 칸에 입력하면 됩니다.
2. **내 과목 → 과목 추가 → 과목 열기 → 회차 추가**를 선택합니다. 회차 제목과 PDF·PPTX 교재 한 개 이상을 입력합니다. 녹음 텍스트는 선택 사항이며, 수업 순서대로 여러 TXT를 한 회차에 올릴 수 있습니다. 교재는 파일당 50MB, TXT는 5MB까지 지원합니다.
3. **분석 시작** 후 회차 목록에서 상태를 확인합니다. 대기·처리 중인 작업은 자동 갱신되고, 완료된 회차에서 요약을 열 수 있습니다. 예시 입력은 `examples/storage.pdf`, `examples/storage.pptx`, `examples/storage.txt`에 있습니다.
4. **회차 요약**에서 슬라이드를 넘겨 교재 요약과 연결된 교수 설명을 읽습니다. PDF 원본을 숨기거나 확대할 수 있습니다. **키워드·강조**에서는 용어를 검색하고 행을 선택해 근거를 확인합니다.
5. **문제 만들기**에서 범위·유형·개수(5~20)를 고릅니다. 로그인 계정당 하루 10회까지 생성할 수 있습니다. 자료가 부족하면 실제 만든 개수를 알려 줍니다. 풀이 도중 다른 화면으로 이동해도 홈에서 이어 풀 수 있습니다.
6. 제출 후 점수와 피드백, 근거를 확인합니다. **오답 노트**에서는 복습 표시와 재풀이, **대시보드**에서는 기간별 정답률과 취약 단원을 확인합니다. **설정**에서 비밀번호 변경, 자료 삭제, 탈퇴를 할 수 있습니다.

로컬 기본 저장소는 `data/library.sqlite3`입니다. 테스트에는 별도 `LECTURE_DB_PATH`를 지정합니다.
로컬 기본 모드는 교재에서 발췌한 요약과 원문 기반 문제를 제공합니다. Azure OpenAI 연결 시 업로드한 자료로 요약·키워드를 생성하고 선택한 범위에서 새 문제를 출제합니다.

## Azure OpenAI 연결

아래 환경 변수를 설정한 뒤 앱을 시작하면 분석 시 교재와 연결된 녹취를 Azure로 전송하며, 문제 생성 시 선택한 범위와 유형을 적용합니다. 문항의 인용 근거가 원문에 있는지 확인한 뒤 표시합니다. 생성한 서술형 문항을 제출하면 답안과 근거를 모델에 보내 연습 점수와 피드백을 받습니다. 배포 모델은 Chat Completions의 JSON 모드를 지원해야 합니다.

| 환경 변수 | 값 |
|---|---|
| `AZURE_OPENAI_ENDPOINT` | Azure OpenAI 리소스의 HTTPS 기본 주소 |
| `AZURE_OPENAI_DEPLOYMENT` | 채팅 모델 배포 이름 |
| `AZURE_OPENAI_API_KEY` | 리소스 API 키 |

[Azure OpenAI JSON 모드 문서](https://learn.microsoft.com/en-us/azure/ai-foundry/openai/how-to/json-mode)

## 매칭 방식

로컬 CPU에서 다국어 MiniLM으로 교재와 녹취의 문장 임베딩을 계산합니다. 비교용 녹취에서 도입부의 추임새와 슬라이드 안내 표현을 정리하고, 원본은 별도로 표시합니다. 긴 텍스트는 모델 입력 길이에 맞춰 나눈 뒤 각 구간의 토큰을 합산해 평균 풀링하고 정규화합니다. 같은 강의 안에서 코사인 유사도가 가장 높은 교재 위치에 연결합니다. 최고 점수가 0.45 미만이거나 1·2위 차이가 0.04 미만인 문단은 확인이 필요한 보충 설명 후보로 표시합니다. 두 수치는 초기 설정값입니다.

Azure에서는 임베딩과 pgvector로 녹취 문단당 후보 페이지를 최대 6개 찾습니다. 채팅 모델이 각 후보의 내용과 녹취를 대조하고, 양쪽 원문에서 인용 근거를 확인할 수 있으면 해당 페이지에 연결합니다. 구체적인 연결 근거가 부족한 문단은 보충 설명으로 표시합니다.

녹취는 파일별로 읽고, 600자를 넘는 문단은 문장과 공백 경계에서 나눕니다. Azure 분석에서는 녹취 파일이 바뀔 때 이전 파일의 마지막 연결 위치를 초기화합니다. 연결되지 않은 문단의 사유도 저장합니다.

녹취가 있는 Azure 분석의 전체 요약은 녹취 순서대로 강의 노트를 누적하면서 생성합니다. 연결된 교재 발췌는 용어와 관련 페이지를 확인하는 데 사용하며, 교재와 연결되지 않은 녹취도 전체 요약의 입력에 포함합니다.

요약 화면의 교수 설명은 해당 슬라이드에 연결된 녹취로 생성합니다. 생성 응답의 근거 인용을 해당 녹취 문단에서 확인한 뒤 설명을 저장합니다. **녹취 원문 보기**와 **슬라이드에 없는 보충 설명**에서 각 문단이 나온 TXT 파일을 확인할 수 있습니다.

[원본 모델 설명](https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2) · [사용한 ONNX 모델](https://huggingface.co/Xenova/paraphrase-multilingual-MiniLM-L12-v2/tree/2c4055b12046f11709e9df2c122e59ffbdc2f900)

## 소스 코드 구성

| 경로 | 역할 |
|---|---|
| `app.py`, `function_app.py` | Streamlit 웹 앱과 Azure Functions의 실행 진입점 |
| `views/` | 화면, 화면 이동, 공통 UI와 스타일 |
| `analysis/` | 교재·녹취 추출, 매칭, 분석 작업과 요약·문제 생성 |
| `storage/` | 계정, 강의 자료와 학습 기록의 DB 저장, Azure Blob과 큐 연결 |
| `deploy/`, `.github/workflows/` | DB 초기화 SQL과 GitHub Actions 배포 설정 |
| `tests/`, `examples/` | 자동 테스트와 예시 자료 |

## 로컬 실행

Python 3.13을 사용합니다. 저장소 폴더에서 운영체제에 맞는 명령을 실행합니다.

### Windows PowerShell

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\hf.exe download Xenova/paraphrase-multilingual-MiniLM-L12-v2 tokenizer.json onnx/model_int8.onnx --revision 2c4055b12046f11709e9df2c122e59ffbdc2f900 --local-dir models/minilm
.\.venv\Scripts\python.exe -m streamlit run app.py
```

### macOS 또는 Linux

```sh
python3 -m venv .venv
./.venv/bin/python -m pip install -r requirements.txt
./.venv/bin/hf download Xenova/paraphrase-multilingual-MiniLM-L12-v2 tokenizer.json onnx/model_int8.onnx --revision 2c4055b12046f11709e9df2c122e59ffbdc2f900 --local-dir models/minilm
./.venv/bin/python -m streamlit run app.py
```

기본 실행 주소는 `http://localhost:8501`입니다. 실행을 종료하려면 터미널에서 `Ctrl+C`를 누릅니다.

[Streamlit 공식 설치 문서](https://docs.streamlit.io/get-started/installation/command-line)

## 제출본 기준 Azure 배포

Linux Web App과 Python Azure Functions는 같은 저장소를 각각 배포합니다. Ubuntu VM의 PostgreSQL에
pgvector를 설치한 후 앱 전용 데이터베이스에서 `psql -v ON_ERROR_STOP=1 -f deploy/schema.sql -f deploy/study.sql`을 실행합니다.
스키마를 만든 계정 또는 해당 테이블과 시퀀스에 읽기·쓰기 권한을 받은 계정으로 접속합니다.
두 앱 모두 VM의 사설 주소에 연결할 수 있도록 가상 네트워크 통합과 DB 접속 규칙을 설정합니다.
Storage 계정에 비공개 Blob 컨테이너 `lecture-sources`와 큐 `lecture-analysis`를 생성합니다.

| 앱 설정 | 사용하는 곳 | 용도 |
|---|---|---|
| `LECTURE_DATABASE_URL` | 웹·함수 | VM의 PostgreSQL 접속 URI. 이 값이 있으면 PostgreSQL 저장과 큐 기반 분석을 사용합니다. |
| `LECTURE_STORAGE` | 웹·함수 | 원본 Blob과 작업 큐가 있는 Storage 계정 연결 문자열 |
| `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_DEPLOYMENT` | 웹·함수 | Azure OpenAI 기본 주소, 키, 채팅 모델 배포 이름 |
| `AZURE_OPENAI_EMBEDDING_DEPLOYMENT` | 함수 | 텍스트 임베딩 모델 배포 이름 |
| `AzureWebJobsStorage`, `FUNCTIONS_WORKER_RUNTIME` | 함수 | Functions 호스트용 Storage 및 Python 워커(`python`). 후자는 호스팅 플랜에서 앱 설정으로 요구할 때 지정합니다. |
| `DOCUMENT_INTELLIGENCE_ENDPOINT`, `DOCUMENT_INTELLIGENCE_KEY` | 함수, 선택 | 텍스트가 비어 있는 PDF 페이지에만 Read OCR을 적용합니다. |
| `LECTURE_DAILY_LIMIT` | 웹, 선택 | 계정당 최근 24시간의 신규 분석 수. 기본 5회 |

연결 문자열과 키는 배포 환경에서 Key Vault 참조로 설정합니다. Web App의 Python 빌드에서
`requirements.txt`를 설치하고 시작 명령을 다음과 같이 지정합니다.

```sh
python -m streamlit run app.py --server.address 0.0.0.0 --server.port 8000 --server.headless true
```

Function App은 저장소 루트의 `host.json`과 `function_app.py`를 사용하는 Python v2 프로젝트입니다.
원격 빌드로 배포하고 함수 목록에서 `analyze_lecture`와 `mark_failed`를 확인합니다.
배포 도구로 Functions Core Tools를 사용하는 경우 저장소 루트에서
`func azure functionapp publish <함수앱이름> --build remote`를 실행합니다.
Application Insights 연결 후 함수 호출 횟수와 실패를 확인합니다.

가입한 계정으로 예시 PDF와 TXT를 올리고 회차 목록에서 처리 상태를 확인합니다. 작업자는 파일 추출,
임베딩과 pgvector 매칭, 페이지별 요약·키워드·세 유형의 문제, 전체 요약을 단계별로 저장합니다.
완료된 강의를 자료함에서 열어 원본, 근거, 풀이 결과를 확인합니다. 같은 과목·회차·파일명·원본으로 다시
등록하면 기존 결과를 엽니다. 실패한 작업은 회차 목록에서 재처리를 누르면 마지막 저장 단계부터 처리합니다.
자료 삭제 시 원본, 벡터, 요약, 해당 강의의 풀이 기록을 함께 삭제합니다.

Azure 모델 없이 로컬 기능을 확인하려면 `LECTURE_DATABASE_URL`을 비워 두고 위의 로컬 실행 절차를 따릅니다.
