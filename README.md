# Weather RAG

SSAFY AI 코어 프로젝트로 만든 RAG 서비스입니다. 선택한 관측 지점의 오늘 날씨를 과거 유사 사례, 최근 10년 기준값과 외부 문서에 비추어 설명하고 답변에서 실제로 인용한 근거만 원문 링크와 함께 보여 주며, 같은 질문을 근거 없는 단순 채팅과 나란히 비교할 수도 있습니다.

![단순 채팅과 RAG 채팅 비교](docs/screenshots/01-compare.png)

- 정량적 성과: [docs/정량적_성과.md](docs/정량적_성과.md)
- 평가와 개선 기록: [docs/RAG_평가와_개선.md](docs/RAG_평가와_개선.md)
- 설계: [docs/RAG_파이프라인_설계.md](docs/RAG_파이프라인_설계.md)
- 요구사항: [docs/요구사항정의서.md](docs/요구사항정의서.md)
- 과제 검증표: [docs/검증결과.md](docs/검증결과.md)
- 출처와 이용 조건: [data/sources.md](data/sources.md)

## 구조

```
[빌드]  build_climate.py   ASOS 일자료 10년 → SQLite(관측·기준값) + Chroma station_meta (지점 97곳)
        build_forecast.py  단기예보 개황 5년 → Chroma forecast_texts (16,434건)
        build_glossary.py  IPCC 용어집 PDF·기상청 특보 기준·예보용어 → Chroma climate_docs (용어 단위 512건)

[질문]  service.ask → LangGraph
          retrieve  지점 정보 + 오늘 개황(항상)
                    → 프롬프트1: 유사 사례가 필요한가, 어느 출처에 무슨 검색어로 찾을까
                    → 유사 사례(개황 문장 유사도 → 그날 관측 → 프롬프트2 선별)
                    → 외부 문서(위키·NASA·NOAA 검색 → 프롬프트2 선별 → 수집·청킹·색인 → 벡터 검색)
          generate  프롬프트3: 근거만 써서 답하고 주장마다 [근거 N] → 인용된 근거만 화면에
```

| 설계 | 이유 |
|---|---|
| 숫자는 SQLite, 문장은 벡터 | 임베딩은 14.1℃와 14.3℃가 가까운 값인지 구분하지 못한다. 기준값과의 차이와 "높음·낮음" 판정은 코드가 계산해 문장으로 넘긴다 |
| 본문을 받기 전에 LLM이 선별 | 검색 결과의 제목과 요약만 보고 먼저 걸러 내어 불필요한 외부 호출과 임베딩을 줄인다 |
| 출처마다 다른 청킹 | 용어집은 용어 하나가 청크 하나, 웹 문서는 1,000자/200자, 개황은 하루치 문단 하나 |
| 검색 결과에 거리 상한 | 벡터 검색은 맞는 문서가 없어도 가장 가까운 결과를 돌려주므로 거리가 먼 청크는 근거에서 뺀다 |
| 인용된 근거만 표시 | 답변에 포함된 `[근거 N]`을 찾아 실제로 쓰인 근거만 제목·유형·원문 링크로 보여 준다 |

## 정량적 성과

`gpt-5-mini` 기준, 골든 질문 가운데 핵심 사실 채점 기준이 있는 25문항으로 측정했습니다. 자세한 내용은 [docs/정량적_성과.md](docs/정량적_성과.md)에 있습니다.

| 성과 | 전 | 후 |
|---|---|---|
| RAG 적용: 기상청 특보·예보용어 질문의 정답 수 | 단순 채팅 5/13 (38%) | RAG 12/13 (92%) |
| 검색어 생성 프롬프트 개선: 핵심 사실 정답 수 | 20/25 (80%) | 24/25 (96%) |

- 근거 없는 `gpt-5-mini`는 황사경보 기준을 400㎍/㎥로 답했고(실제 800), RAG는 기상청 발표기준을 근거로 800㎍/㎥를 답했습니다.
- 프롬프트 개선은 모델이 검색어에 용어 이름("폭염") 대신 묶음 이름("기상특보 발표기준")을 쓰던 문제를 고친 것입니다. 검색어 형식을 예시로 제시하고 실제로 나온 잘못된 검색어를 금지 예시로 적었습니다. 정답이 늘어난 4문항은 모두 기상청 용어 문항(8/13 → 12/13)입니다.

## 평가와 개선

골든셋(검색 66문항, 질문→답 40문항)을 만들어 기준 수치를 측정하고 실패 문항의 원인을 수정한 뒤 같은 문항으로 다시 평가했습니다(채팅 모델 `gpt-6-luna`). 평가 방법과 실패 분석, 실험 후 제외한 시도까지 [docs/RAG_평가와_개선.md](docs/RAG_평가와_개선.md)에 정리했습니다.

| | 고치기 전 | 고친 뒤 |
|---|---|---|
| 검색 단독: 기상청 용어 1순위 적중 | 23/30 (77%) | 28/30 (93%) |
| 검색 단독: IPCC 용어집 1순위 적중 | 17/26 (65%) | 25/26 (96%) |
| 질문→답: 기대한 문서가 문맥에 들어옴 | 23/28 (82%) | 28/28 (100%) |
| 질문→답: 답에 핵심 사실이 있음 | 20/25 (80%) | 24/25, 25/25 (2회 실행) |
| 질문→답: 넣은 외부 근거 중 답이 인용한 비율 | 26% | 43%, 46% |
| 답할 수 없는 질문에 모른다고 답함 | 6/6 | 6/6 |

- 색인 대상 텍스트(특보 등급을 용어와 합치고 정의 없는 참조 항목 172개 제외), 프롬프트1의 출처별 검색어 규칙, 검색 결과의 거리 상한, 검색어 일괄 임베딩, 기상청 실시간 응답 캐싱을 개선했습니다.
- 반면 근거 충실도(LLM 판정 99% → 97%, 96%)와 기상청 호출을 뺀 처리 시간(중앙값 5.0초 → 5.2초)은 나아지지 않았습니다.
- 임베딩 유사도 캐시, 거리순 목록 병합, 참조 항목 별칭은 실험해 본 뒤 제외했습니다.

### RAG가 없을 때와 비교

같은 문항을 근거 없는 단순 채팅으로도 실행하고 답변 모델을 가벼운 `gpt-5-mini`로 바꿔 다시 측정했습니다. 아래 표는 답변에 핵심 사실이 포함된 문항 수입니다(총 25문항).

| 모델 | 단순 채팅 | RAG |
|---|---|---|
| `gpt-6-luna` | 19/25 (76%) | 24~25/25 (3회 실행) |
| `gpt-5-mini` | 15/25 (60%) | 24/25 (96%) |

- 차이는 기상청 특보와 예보용어 문항에서 납니다. `gpt-5-mini`는 근거 없이 13문항 중 5개만 맞혔고(황사경보 기준을 400㎍/㎥로 답함, 실제 800) RAG로는 12개를 맞혔습니다.
- `gpt-5-mini` RAG는 처음에 20/25였습니다. 검색어에 용어 이름 대신 묶음 이름("기상특보 발표기준")을 쓰는 것이 원인이어서 프롬프트1에 규칙 두 줄을 더해 24/25가 됐습니다.
- 다만 가벼운 모델을 쓰면 평균 응답 시간이 7초에서 29초로 느려지고 근거 충실도 판정도 96~99%에서 89%로 떨어집니다.
- 기본 모델은 `gpt-5-mini`입니다(`code/config.toml`의 `chat_model`).

## 설치와 실행

Python 3.11 이상.

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt      # Windows: .\.venv\Scripts\python.exe -m pip install -r requirements.txt
cp .env.example .env                            # 아래 세 값을 채운다
```

```
GMS_KEY=SSAFY GMS 키 (채팅·임베딩 모델)
KMA_API_KEY=기상청 API허브 키 (지상관측 일자료·지점 정보·단기예보 개황 활용신청 필요)
WIKI_CONTACT=영문 이메일 (외부 출처 User-Agent 연락처. 없으면 앱이 시작되지 않음)
```

```bash
cd code
python build_climate.py     # ASOS 10년 일자료 → weather.db + 지점 색인
python build_forecast.py    # 단기예보 개황 5년(관할 지방청 9곳) → 개황 색인
python build_glossary.py    # IPCC 용어집·기상청 특보 기준·예보용어 → 외부 문서 색인(공통)
streamlit run app.py
```

내려받은 원문은 `data/raw/`에 저장되므로 다시 실행할 때 API를 새로 호출하지 않으며 변경된 문서만 재임베딩합니다. 초기 빌드에서는 원문 수집과 약 1.7만 건 임베딩을 포함해 10분 안팎이 걸립니다.

## 테스트와 평가

```bash
cd code
python -m unittest discover -s tests                      # 단위·화면 테스트 84개 (네트워크·LLM 없이)
python -m scripts.eval_rag retrieval                      # 검색 단독 평가 (LLM 호출 없음)
python -m scripts.eval_rag e2e --label after --fresh      # 골든 질문 40개 → data/eval/runs/after.json
python -m scripts.eval_rag report baseline after          # 저장된 실행 비교
python -m scripts.eval_rag plain --label plain_mini       # 근거 없는 단순 채팅을 같은 문항으로 채점
python -m scripts.eval_rag e2e --label luna --fresh --model gpt-6-luna   # 답하는 모델만 바꿔 평가
python -m scripts.backtest_cases                          # 유사 사례 사후 검증 (LLM 호출 없음)
python -m scripts.compare_mmr                             # 유사도 vs MMR 근거 비교
python -m scripts.compare_rag                             # 대표 질문 5개 RAG 전후 답변 비교
```

검색과 청킹 값(청크 1,000자/200자, top_k 4, 거리 상한 1.3, 검색 방식)과 모델명은 `code/config.toml`에 있고 `--set top_k=8`처럼 한 번의 평가 실행에만 임시로 바꿔 적용할 수 있습니다.

## 시연

앱을 띄워 직접 질문하고 찍은 화면입니다(2026-12-07, 서울 지점, `gpt-5-mini`).

| 특보 기준 질문 | 과거 유사 사례 질문 |
|---|---|
| ![특보 기준 질문](docs/screenshots/05-terms.png) | ![유사 사례 질문](docs/screenshots/06-cases.png) |
| "한파경보 기준이 뭐야?"를 물으면 단순 채팅은 실제와 다른 기준(-12℃, 체감온도 -25℃)을 답하고 RAG는 미리 색인한 기상청 특보 발표기준에서 찾아 원문 링크와 함께 답합니다. | "오늘 같은 예보가 나왔던 날 서울의 실제 최고기온은?"이라는 질문에는 오늘 개황과 비슷했던 날을 찾아 그날 관측값으로 답합니다. |

| 채팅 속 지명으로 지점 바꾸기 | 근거에 없는 질문 |
|---|---|
| ![지점 바꾸기](docs/screenshots/07-location.png) | ![근거에 없는 질문](docs/screenshots/08-abstain.png) |
| 서울 지점을 보던 중 "부산은 오늘 우산 챙겨야 해?"라고 물으면 어느 지점으로 답할지 먼저 묻습니다. | "1950년 1월 1일 서울 최저기온은?"처럼 관측 기간 밖을 물으면 관측은 최근 10년치만 있어 근거에서 확인되지 않는다고 답합니다. |

| 오늘 날씨 리포트 | 조건으로 지점 찾기 | 근거 찾는 과정 |
|---|---|---|
| ![리포트](docs/screenshots/02-report.png) | ![조건 탐색](docs/screenshots/03-explore.png) | ![진행 상태](docs/screenshots/04-steps.png) |
| 오늘 관측을 최근 10년 기준값과 비교한 표와 해설 | "겨울에 아주 춥고 산이 많은 곳"에 맞는 지점 후보 | 답하기 전에 거친 단계를 펼쳐 볼 수 있습니다 |

## 과제 기능 대조 (2회차)

| 구분 | ID | 기능 | 구현 |
|---|---|---|---|
| 필수 | F2001~F2002 | 지점 97곳 메타데이터 색인 | `build_climate.py`, `station_meta` |
| 필수 | F2003~F2005 | 검색어 추출 → 외부 문서 선별·수집 → 청킹·색인 | `domain/prompts.py`, `rag/collect.py`, `rag/sources/` |
| 필수 | F2006~F2008 | 근거 검색·병합, LangGraph retrieve/generate, 인용된 근거만 표시 | `rag/retriever.py`, `rag/graph.py`, `rag/evidence.py` |
| 필수 | F2009 | 지점 선택(사이드바·채팅 속 지명) + 지점별 대화 기록 | `app.py` |
| 필수 | F2010 | 과거 유사 사례, 오늘 날씨 리포트 | `domain/cases.py`, `service.today_report` |
| 필수 | F2011 | 조건으로 지점 찾기 | `service.explore` |
| 필수 | F2012 | 진행 상태, 키 누락·색인 없음 안내, 기상청 안내 문구 | `service.check_ready`, `app.py` |
| 심화 | F2013 | HTML·CSS·JS 화면 | 미구현. 화면은 `service`만 호출하도록 분리해 둠 |
| 심화 | F2014 | MMR 검색 | `config.toml`의 `search_type = "mmr"`, `scripts/compare_mmr.py` |
| 심화 | F2015 | RAG 사용 전후 비교 | 화면 양쪽 채팅, `scripts/compare_rag.py`, `scripts/eval_rag.py` |
| 심화 | F2016 | 여러 종류의 문서 출처 결합 | 웹 문서·PDF 용어집·기상청 페이지·기상청 API 개황 |

## 데이터 출처와 이용 조건

자세한 내용은 [data/sources.md](data/sources.md).

- 기상청 API허브(ASOS 일자료, 지점 정보, 단기예보 개황)는 기상자료개방포털 공공누리 출처표시 조건을 따릅니다.
- 한국어 위키백과는 CC BY-SA 4.0을 따릅니다.
- NASA science.nasa.gov는 미국에서 대체로 저작권 대상이 아니며 NASA 출처를 표기합니다.
- IPCC AR6 WG1 용어집은 비상업 용도의 짧은 발췌를 원출처와 함께 표시합니다.
- NOAA Climate.gov, 기상청 날씨누리
