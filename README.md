# 날씨 RAG와 플래너

SSAFY AI 코어 프로젝트 2·3회차를 통합한 날씨 서비스입니다. FastAPI의 한 화면에서 야외 활동 시간을 찾는 **날씨 플래너**와 과거 관측·문서를 근거로 답하는 **날씨 RAG**를 사용할 수 있습니다.

- **날씨 플래너**는 지역·시간별 예보·일출·일몰을 조회해 강수확률이나 풍속 등 조건에 맞는 활동 시간을 추천합니다. 추천 계획의 저장·수정·삭제와 실행 기록 조회를 제공합니다.
- **날씨 RAG**는 선택한 관측 지점의 오늘 개황을 과거 유사 사례, 최근 10년 기준값, 외부 문서에 비추어 설명하고 답변에 인용한 근거를 보여 줍니다. 단순 채팅과 RAG 비교, 오늘 리포트, 조건 기반 지점 탐색은 기존 Streamlit 화면에서 사용할 수 있습니다.

- 설계: [docs/RAG_파이프라인_설계.md](docs/RAG_파이프라인_설계.md) · 요구사항: [docs/요구사항정의서.md](docs/요구사항정의서.md) · 검증: [docs/검증결과.md](docs/검증결과.md)
- 용어: [GLOSSARY.md](GLOSSARY.md) · 설계 결정: [docs/adr/](docs/adr/) · 출처·이용 조건: [data/sources.md](data/sources.md)
- 3회차 기능과 설계·검증 자료는 [날씨 플래너 문서](docs/weather_planner/README.md)에 있습니다.

## 설치

Python 3.11 이상을 사용합니다. Windows PowerShell에서 저장소 루트를 열고 실행합니다.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

저장소 루트 `.env`에 발급받은 값을 설정합니다. 플래너의 자연어 요청에는 `GMS_KEY`를 사용하고, 날씨 RAG에는 세 값과 색인이 필요합니다.

```
GMS_KEY=SSAFY GMS 키
KMA_API_KEY=기상청 API허브 키 (지상관측 일자료·지점 정보·단기예보 개황·평년값 활용신청 필요)
WIKI_CONTACT=영문 이메일 (외부 출처 User-Agent 연락처. 없으면 앱이 시작되지 않음 — NF2006)
```

## 통합 웹 실행

```powershell
cd code
..\.venv\Scripts\python.exe -m uvicorn planner.api:app
```

브라우저에서 `http://127.0.0.1:8000`을 열고 메뉴에서 기능을 선택합니다. API 명세는 같은 주소의 `/docs`에 있습니다. 플래너의 예보·계획은 색인 준비 전에도 사용할 수 있습니다. 두 회차의 임베딩 모델과 색인 경로는 `code/config.toml`을 공유합니다.

## 데이터 준비와 색인

```bash
cd code
python build_climate.py    # ASOS 10년 일자료 → weather.db(관측·기준값) + 지점 색인(97곳)
python build_forecast.py   # 단기예보 개황 5년(관할 지방청 9곳) → 개황 색인
python build_glossary.py   # IPCC 용어집·기상청 특보 기준·예보용어 → 외부 문서 색인(공통)
```

받은 원문은 `data/raw/`에 남아, 다시 실행하면 API를 부르지 않는다. 두 번째 실행부터는 바뀐 문서만 다시 색인한다.

## 2회차 Streamlit 실행

```bash
cd code
streamlit run app.py
```

## 2회차 기능

| 구분 | ID | 기능 | 구현 |
|---|---|---|---|
| 필수 | F2001~F2002 | 지점 97곳 메타데이터 색인 | `build_climate.py`, `station_meta` |
| 필수 | F2003~F2005 | 검색어 추출 → 외부 문서 선별·수집 → 청킹·색인 | `domain/prompts.py`, `rag/collect.py`, `rag/sources/` |
| 필수 | F2006~F2008 | 근거 병합, LangGraph retrieve/generate, 인용된 근거만 표시 | `rag/graph.py`, `rag/evidence.py` |
| 필수 | F2009 | 지점 선택(사이드바·채팅 속 지명) + 지점별 대화 기록 | `app.py` |
| 필수 | F2010 | 과거 유사 사례, 오늘 날씨 리포트 | `domain/cases.py`, `service.today_report` |
| 필수 | F2011 | 조건으로 지점 찾기 | `service.explore` |
| 필수 | F2012 | 진행 상태, 키 누락·색인 없음 안내, 기상청 안내 문구 | `service.check_ready`, `app.py` |
| 심화 | F2013 | HTML·CSS·JS 화면 | 통합 웹의 RAG 대화는 `/api/rag/chat`으로 `service.ask`를 호출 |
| 심화 | F2014 | MMR 검색 | `config.toml`의 `search_type = "mmr"`, `scripts/compare_mmr.py` |
| 심화 | F2015 | RAG 사용 전후 비교 | 화면 양쪽 채팅, `scripts/compare_rag.py` |
| 심화 | F2016 | 여러 종류의 문서 출처 결합 | 웹 문서·PDF 용어집·기상청 페이지·기상청 API 개황 |

검색·청킹 값(청크 1,000자/200자, top_k 4, 검색 방식, 유사 사례 후보 수)과 모델명은 `code/config.toml`에 있다.

## 테스트와 검증

```bash
cd code
python -m unittest discover -s tests -v   # 두 회차의 단위·화면·API 통합 테스트
python -m scripts.backtest_cases          # 유사 사례 사후 검증 (LLM 호출 없음)
python -m scripts.compare_mmr             # 유사도 vs MMR 근거 비교
python -m scripts.compare_rag             # 대표 질문 5개 RAG 전후 비교·처리 시간
```

## 데이터 출처와 이용 조건

자세한 내용은 [data/sources.md](data/sources.md).

- 기상청 API허브(ASOS 일자료, 지점 정보, 단기예보 개황) — 기상자료개방포털 공공누리 출처표시 조건 표기
- 한국어 위키백과 — CC BY-SA 4.0
- NASA science.nasa.gov — 미국에서 대체로 저작권 대상 아님, NASA 출처 표기
- IPCC AR6 WG1 용어집 — 비상업 용도의 짧은 발췌를 원출처와 함께 표시
- NOAA Climate.gov, 기상청 날씨누리 — 이용 조건 **미확인**(제출 전 확인 필요)
- 플래너의 Open-Meteo, GeoNames, Sunrise-Sunset.org 이용 조건은 [날씨 플래너 문서](docs/weather_planner/README.md)에 있습니다.
