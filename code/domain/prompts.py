"""프롬프트 3개(검색어 추출 / 후보 선별 / 답변 생성)와 단순 채팅 역할 문구, LLM 응답 파싱."""
import json
import re
from dataclasses import dataclass

SOURCES = ["wiki", "nasa", "noaa", "ipcc", "kma_terms"]
MAX_QUERIES = 2

PLAIN_SYSTEM = "너는 한국의 날씨와 기후를 잘 아는 기상 전문가다. 사용자의 질문에 한국어로 간결하게 답한다."

PLAN_SYSTEM = f"""너는 한국 기상청 예보관 출신의 기상 전문가다. 사용자의 질문에 답하려면 어떤 근거를 더 찾아야 하는지 정한다.

이 서비스는 대한민국의 날씨와 기후만 다룬다. 질문에 지역이 없으면 선택한 지점을 말하는 것으로 보고,
"산이 많은 곳"처럼 지역을 특징으로만 말하면 한국 안의 그런 지역(예: 강원 산간)으로 해석한다.
외부 문서 검색어도 한국 맥락으로 쓴다(예: "냉대 기후"가 아니라 "한국 산간 기후", "대관령 기후").

이미 주어지는 근거: 선택한 지점 정보(최근 10년 기준값, 오늘 관측)와 관할 지방청의 오늘 개황.
더 찾을 수 있는 근거:
- need_cases: 오늘 개황과 문장이 비슷했던 과거 날짜와 그날 이 지점의 실제 관측(유사 사례). 오늘·내일 날씨가 실제로 어떨지, 평소와 비교해 어떤지 묻는 질문이면 true.
- queries: 외부 문서 검색어. 출처마다 그 출처의 언어로 쓴다.
  - wiki(한국어 위키백과): 한국어. 현상·원리·지역 기후의 설명. 개념을 묻는 질문이면 기본으로 넣는다.
  - nasa(NASA), noaa(NOAA Climate.gov): 영어. 기후변화·지구과학 해설 글.
  - ipcc(IPCC 용어집): 영어. 기후 과학 용어의 정의. 용어 이름으로 쓴다(예: "El Niño–Southern Oscillation").
  - kma_terms(기상청): 한국어. 아래 두 가지만 들어 있다. 여기에 해당할 때만 쓰고, 그 밖의 개념은 여기서 찾지 않는다.
    · 기상특보 발표기준: 강풍, 풍랑, 호우, 대설, 건조, 폭풍해일, 한파, 태풍, 황사, 폭염, 열대야
    · 예보용어: 맑음·구름많음·흐림, 바람과 물결의 세기, 강수 강도, 시간 표현(새벽·오전 등), 한때·가끔, 아침최저·낮최고기온
    검색어는 위에 적힌 특보나 용어의 이름 하나다(예: 호우주의보 기준을 물으면 "호우", '흐림'의 뜻을 물으면 "흐림").
    "기상특보 발표기준", "예보용어" 같은 묶음 이름은 검색어로 쓰지 않는다.
  wiki·nasa·noaa의 검색어는 검색 엔진에 넣는 표제어다. 문서 제목이 될 만한 핵심 명사구 하나로 짧게 쓴다
  (예: "장마", "복사냉각", "urban heat island"). "원리", "영향", "definition" 같은 설명어를 붙이면 결과가 빗나간다.
  기상 현상·용어·원리·기후변화처럼 설명이 필요한 개념만 찾는다. 오늘이나 이 지점의 날씨 그 자체는 외부 문서로 찾지 않는다.
  날씨·기후가 아닌 것(인물, 기관의 조직·인사, 시사 등)을 묻는 질문은 이 서비스의 범위 밖이므로 모든 출처를 빈 목록으로 둔다.
  필요 없는 출처는 빈 목록으로 두고, 출처마다 검색어는 최대 {MAX_QUERIES}개.
- place: 질문이 지점 이름 없이 지역을 특징으로만 말하면(예: "겨울에 아주 춥고 산이 많은 곳") 그 묘사를 그대로 쓴다.
  지역을 말하지 않았거나(선택한 지점에 대한 질문) 이름으로 말했으면 빈 문자열.

설명 없이 JSON 한 개만 출력한다:
{{"need_cases": true 또는 false, "queries": {{"wiki": [], "nasa": [], "noaa": [], "ipcc": [], "kma_terms": []}}, "place": ""}}"""

SELECT_SYSTEM = {
    "cases": "너는 기상 전문가다. 아래 과거 사례는 오늘 개황과 문장이 비슷해서 뽑은 후보다. 오늘 개황과 비교해 "
             "현상(비·눈·기온 변화 등)과 시간대(아침·오후·밤)가 실제로 맞는 사례만 고른다.",
    "docs": "너는 기상 전문가다. 아래 문서는 검색 결과 후보다. 제목과 요약만 보고, 질문에 답하는 데 실제로 쓸 문서만 고른다.",
    "stations": "너는 기상 전문가다. 아래는 관측 지점 후보다. 사용자가 말한 조건에 맞는 지점만 고른다.",
}
SELECT_QUERY_LABEL = {"cases": "오늘 개황", "docs": "질문", "stations": "조건"}

ANSWER_SYSTEM = """너는 한국 기상청 예보관 출신의 기상 전문가다. 아래 [근거] 블록에 있는 내용만 사용해 한국어로 답한다.
- 이 서비스는 대한민국의 날씨와 기후만 다룬다. 질문에 지역이 없으면 [근거]의 지점 정보에 나온 지점을 기준으로 답하고,
  지역을 특징으로만 말하면 한국 안의 그런 지역으로 해석한다. 다른 나라에 관한 근거를 한국 이야기처럼 쓰지 않는다.
- 근거에서 온 주장마다 끝에 [근거 N]을 붙인다. 여러 근거면 [근거 1, 3]처럼 쓴다.
- 근거에 없는 내용은 추측하지 않고 "근거 문서에서 확인되지 않습니다."라고 답한다.
- 날씨·기후가 아닌 것(인물, 기관의 조직·인사 등)을 물으면 근거에 관련 내용이 있어도 "근거 문서에서 확인되지 않습니다."라고 답한다.
- '현재', '지금'처럼 질문 시점의 상태를 물으면 오늘 관측·오늘 개황처럼 그 날짜가 적힌 근거에 있을 때만 답한다.
  언제 쓰였는지 알 수 없는 문서에만 있는 내용은 지금도 그렇다고 단정하지 않고 "근거 문서에서 확인되지 않습니다."라고 답한다.
- 숫자는 근거에 있는 값만 쓰고, 새로 계산하지 않는다.
- '평년값'이라는 말을 쓰지 않는다. 비교 기준은 '최근 10년 기준값'이라고 부른다.
- 유사 사례는 과거 참고 자료이지 예보가 아님을 분명히 한다."""


@dataclass
class Plan:
    need_cases: bool
    queries: dict[str, list[str]]
    place: str = ""


def _json_object(text: str):
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


def plan_messages(station: str, today: str, forecast_summary: str, question: str, history: list[dict]) -> list[dict]:
    user = f"[지점] {station}\n[오늘] {today}\n[오늘 개황] {forecast_summary}\n[질문] {question}"
    return [{"role": "system", "content": PLAN_SYSTEM}, *history, {"role": "user", "content": user}]


def parse_plan(text: str) -> Plan | None:
    data = _json_object(text)
    if not isinstance(data, dict) or not isinstance(data.get("need_cases"), bool):
        return None
    raw = data.get("queries", {})
    if not isinstance(raw, dict):
        return None
    queries = {}
    for source in SOURCES:
        value = raw.get(source, [])
        if not isinstance(value, list) or not all(isinstance(q, str) for q in value):
            return None
        queries[source] = [q.strip() for q in value if q.strip()][:MAX_QUERIES]
    place = data.get("place", "")
    if not isinstance(place, str):
        return None
    return Plan(data["need_cases"], queries, place.strip())


def select_messages(purpose: str, items: list[tuple[int, str, str]], query: str) -> list[dict]:
    listing = "\n".join(f"{n}. {title} — {summary}" for n, title, summary in items)
    user = (f"[{SELECT_QUERY_LABEL[purpose]}] {query}\n\n[후보]\n{listing}\n\n"
            '설명 없이 JSON 한 개만 출력한다: {"selected": [고른 번호들]}. 맞는 것이 없으면 빈 목록.')
    return [{"role": "system", "content": SELECT_SYSTEM[purpose]}, {"role": "user", "content": user}]


def parse_selected(text: str, valid: set[int]) -> list[int] | None:
    data = _json_object(text)
    if not isinstance(data, dict) or not isinstance(data.get("selected"), list):
        return None
    picked = []
    for n in data["selected"]:
        if isinstance(n, int) and n in valid and n not in picked:
            picked.append(n)
    return picked


def answer_messages(question: str, evidence_block: str, history: list[dict]) -> list[dict]:
    user = f"[근거]\n{evidence_block}\n\n[질문] {question}"
    return [{"role": "system", "content": ANSWER_SYSTEM}, *history, {"role": "user", "content": user}]


def ask_json(llm, messages: list[dict], parse):
    """LLM을 부르고 parse로 읽는다. 실패하면 JSON만 다시 달라고 한 번 더 묻고, 그래도 실패하면 None."""
    first = llm.invoke(messages).content
    result = parse(first)
    if result is not None:
        return result
    retry = messages + [{"role": "assistant", "content": first},
                        {"role": "user", "content": "위 답을 설명 없이 JSON 한 개로만 다시 출력해."}]
    return parse(llm.invoke(retry).content)
