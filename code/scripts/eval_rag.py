"""RAG 평가: 검색 단독(retrieval)과 질문→답 전체(e2e).

    cd code
    python -m scripts.eval_rag retrieval                    # 고정 색인(기상청 용어·IPCC)에서 검색만. LLM을 부르지 않는다
    python -m scripts.eval_rag e2e --label baseline --fresh # 골든 질문 전체 → data/eval/runs/baseline.json
    python -m scripts.eval_rag report baseline after        # 저장된 실행을 나란히 요약
    python -m scripts.eval_rag e2e --label top_k8 --fresh --only kma,con --set top_k=8   # 설정값 하나만 바꿔 비교

골든셋은 data/eval/retrieval.json, data/eval/questions.json. 채점 기준과 결과 해석은 docs/RAG_평가와_개선.md.
--fresh는 질문 시 수집한 문서와 캐시를 지우고 시작한다(실행끼리 같은 조건으로 비교하려고). 고정 색인은 남는다.
"""
import argparse
import json
import re
import statistics
import time
from collections import defaultdict
from contextlib import ExitStack
from unittest.mock import patch

import service
from config import CONFIG, DATA_DIR
from domain.prompts import Plan, ask_json
from rag import graph
from rag.evidence import evidence_block
from rag.retriever import search_docs

EVAL_DIR = DATA_DIR / "eval"
ABSTAIN = "확인되지 않"
ITEM_KINDS = ("지점 정보", "오늘 개황", "유사 사례")  # 항상 넣는 근거. 나머지가 검색해서 넣은 외부 문서
# rag.graph 안에서 단계별로 걸린 시간을 재려고 감싸는 이름들
STAGES = {"fetch_today_obs": "관측", "fetch_latest_forecast": "개황", "ask_json": "프롬프트1",
          "case_candidates": "유사 사례", "select_cases": "유사 사례", "collect": "수집", "search_docs": "검색"}
JUDGE_SYSTEM = """너는 RAG 답변 검수자다. [근거]와 [답변]을 비교한다.
답변에서 사실을 주장하는 문장을 세고(claims), 그 가운데 [근거] 어디에도 뒷받침이 없는 문장을 센다(unsupported).
"근거 문서에서 확인되지 않습니다" 같은 유보 문장과 안내 문장은 세지 않는다.
설명 없이 JSON 한 개만 출력한다: {"claims": 정수, "unsupported": 정수, "examples": ["뒷받침 없는 문장"]}"""


def load(name: str) -> list[dict]:
    return json.loads((EVAL_DIR / name).read_text(encoding="utf-8"))


def matches(expect, titles: list[str]) -> bool:
    """expect(문자열 또는 그중 하나면 되는 목록)가 제목 어디에 들어 있는가."""
    return any(e in t for e in ([expect] if isinstance(expect, str) else expect) for t in titles)


# ── 검색 단독 ────────────────────────────────────────────────────────────────────────
def run_retrieval() -> None:
    """검색어 하나 → 기대한 용어가 몇 번째에 나오는가. 지점 '-'로 물어 공통(고정) 문서만 본다."""
    from rag.store import get_store
    store, gold, depth = get_store("climate_docs"), load("retrieval.json"), 8
    print("| 검색 방식 | 출처 | 문항 | hit@1 | hit@4 | hit@8 | MRR |\n|---|---|---|---|---|---|---|")
    for search_type in ("similarity", "mmr"):
        ranks = defaultdict(list)
        with patch.dict(CONFIG["rag"], {"search_type": search_type, "top_k": depth}):
            for g in gold:
                titles = [d.metadata["title"] for d in search_docs(store, "-", Plan(False, {g["source"]: [g["q"]]}))]
                rank = next((i for i, t in enumerate(titles, 1) if matches(g["expect"], [t])), None)
                ranks[g.get("group", g["source"])].append(rank)
                if search_type == "similarity" and rank != 1:
                    print(f"<!-- {rank or '없음'}위: [{g.get('group', g['source'])}] {g['q']} → 1위 {titles[0] if titles else '-'} -->")
        ranks["전체"] = [r for rs in ranks.values() for r in rs]
        for source, rs in ranks.items():
            hit = lambda k: sum(1 for r in rs if r and r <= k) / len(rs)  # noqa: E731
            mrr = sum(1 / r for r in rs if r) / len(rs)
            print(f"| {search_type} | {source} | {len(rs)} | {hit(1):.0%} | {hit(4):.0%} | {hit(8):.0%} | {mrr:.2f} |")


# ── 질문 → 답 전체 ───────────────────────────────────────────────────────────────────
def timed(fn, bucket: dict, name: str):
    def wrapper(*args, **kwargs):
        start = time.perf_counter()
        try:
            return fn(*args, **kwargs)
        finally:
            bucket[name] += time.perf_counter() - start
    return wrapper


def ask_timed(svc, g: dict) -> tuple[service.Answer, float, dict]:
    stages, generate_at = defaultdict(float), []

    def mark_generate(items):  # generate 노드는 근거 블록을 만드는 것으로 시작한다
        generate_at.append(time.perf_counter())
        return evidence_block(items)

    with ExitStack() as stack:
        for attr, name in STAGES.items():
            stack.enter_context(patch.object(graph, attr, timed(getattr(graph, attr), stages, name)))
        stack.enter_context(patch.object(graph, "evidence_block", mark_generate))
        start = time.perf_counter()
        answer = svc.ask(g["stn"], g["q"], [], place_resolved=True)  # 지점 후보 되묻기는 평가 대상이 아니다
        end = time.perf_counter()
    stages["생성"] = end - generate_at[-1]  # 관측은 다른 단계와 겹쳐 받으므로 단계 합이 전체보다 클 수 있다
    return answer, end - start, {k: round(v, 2) for k, v in stages.items()}


def parse_judge(text: str):
    m = re.search(r"\{.*\}", text, re.S)
    try:
        data = json.loads(m.group(0)) if m else None
    except json.JSONDecodeError:
        return None
    ok = isinstance(data, dict) and all(isinstance(data.get(k), int) for k in ("claims", "unsupported"))
    return {"claims": data["claims"], "unsupported": min(data["unsupported"], data["claims"]),
            "examples": data.get("examples", [])} if ok else None


def run_e2e(label: str, fresh: bool, only: str | None) -> None:
    svc = service.create()
    if fresh:
        svc.deps.climate_docs._collection.delete(where={"stn": {"$ne": "common"}})
        svc.deps.cache.executescript("DELETE FROM queries; DELETE FROM selection;")
        svc.deps.cache.commit()
    records = []
    for g in load("questions.json"):
        if only and not g["id"].startswith(tuple(only.split(","))):
            continue
        first, t1, stages = ask_timed(svc, g)
        second, t2, stages2 = ask_timed(svc, g)   # 같은 질문을 바로 다시: 캐시가 걸리는가
        judge = ask_json(svc.deps.llm, [
            {"role": "system", "content": JUDGE_SYSTEM},
            {"role": "user", "content": f"[근거]\n{evidence_block(first.evidence)}\n\n[답변]\n{first.text}"}], parse_judge)
        records.append({
            "id": g["id"], "q": g["q"], "answer": first.text, "t1": round(t1, 1), "t2": round(t2, 1), "stages": stages, "stages2": stages2,
            "need_cases": first.plan.need_cases, "queries": first.plan.queries, "queries2": second.plan.queries,
            "evidence": [[e.kind, e.title] for e in first.evidence], "cited": [n for n, _ in first.cited],
            "recollected": any(s.startswith("새로 수집한 문서") for s in second.steps), "judge": judge})
        print(f"{g['id']:<10} {t1:5.1f}초 / {t2:5.1f}초  {grade(g, records[-1])}", flush=True)
    out = EVAL_DIR / "runs" / f"{label}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"ran_at": f"{service.now():%Y-%m-%d %H:%M}", "config": CONFIG["rag"], "records": records},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n저장: {out}\n")
    report([label])


def grade(g: dict, r: dict) -> dict:
    """골든 문항에 적힌 기대만 채점한다. 적히지 않은 항목은 결과에 넣지 않는다(분모에서 빠진다)."""
    asked = {s for s, qs in r["queries"].items() if qs}
    titles = [title for _, title in r["evidence"]]
    cited = [titles[n - 1] for n in r["cited"]]
    out = {}
    if "need_cases" in g or "sources" in g or "external" in g:
        out["라우팅"] = (g.get("need_cases", r["need_cases"]) == r["need_cases"]
                      and set(g.get("sources", [])) <= asked and (g.get("external", True) or not asked))
    if "doc" in g:
        out["문맥 적중"] = matches(g["doc"], titles)
        out["인용 적중"] = matches(g["doc"], cited)
    if "facts" in g:
        out["핵심 사실"] = all(re.search(f, r["answer"]) for f in g["facts"])
    if g.get("abstain"):
        out["거절"] = ABSTAIN in r["answer"]
    else:
        out["인용 있음"] = bool(r["cited"])
    return out


def report(labels: list[str]) -> None:
    gold = {g["id"]: g for g in load("questions.json")}
    columns, failures = [], []
    for label in labels:
        run = json.loads((EVAL_DIR / "runs" / f"{label}.json").read_text(encoding="utf-8"))
        records = [r for r in run["records"] if r["id"] in gold]
        scores, stage_sum = defaultdict(list), defaultdict(float)
        for r in records:
            for name, ok in grade(gold[r["id"]], r).items():
                scores[name].append(ok)
            for name, sec in r["stages"].items():
                stage_sum[name.replace("생성·기타", "생성")] += sec
        col = {name: f"{sum(v)}/{len(v)} ({sum(v) / len(v):.0%})" for name, v in scores.items()}
        judged = [r["judge"] for r in records if r["judge"] and r["judge"]["claims"]]
        claims, bad = sum(j["claims"] for j in judged), sum(j["unsupported"] for j in judged)
        col["근거 충실도(LLM 판정)"] = f"{claims - bad}/{claims} ({(claims - bad) / claims:.0%})" if claims else "-"
        outside = [(n, kind) for r in records for n, (kind, _) in enumerate(r["evidence"], 1) if kind not in ITEM_KINDS]
        used = sum(1 for r in records for n, (kind, _) in enumerate(r["evidence"], 1)
                   if kind not in ITEM_KINDS and n in r["cited"])
        col["외부 근거 활용률(인용된 청크/넣은 청크)"] = f"{used}/{len(outside)} ({used / len(outside):.0%})" if outside else "-"
        ext = [r for r in records if any(r["queries"].values())]
        col["2회차에 검색어가 같음"] = f"{sum(r['queries'] == r['queries2'] for r in ext)}/{len(ext)}"
        col["2회차에 다시 수집함"] = f"{sum(r['recollected'] for r in ext)}/{len(ext)}"
        for name, key, rs in (("전체", "t1", records), ("외부 문서 질문", "t1", ext), ("외부 문서 질문 2회차", "t2", ext)):
            ts = [r[key] for r in rs]
            col[f"처리 시간 · {name}"] = f"평균 {statistics.mean(ts):.1f}초 / 중앙 {statistics.median(ts):.1f}초 / 최대 {max(ts):.1f}초"
        for name, total in stage_sum.items():
            col[f"단계 평균 · {name}"] = f"{total / len(records):.1f}초"
        columns.append(col)
        failures.append(f"{label} ({run['ran_at']}, {len(records)}문항) 실패: " + ", ".join(
            f"{r['id']}[{'·'.join(k for k, ok in grade(gold[r['id']], r).items() if not ok)}]"
            for r in records if not all(grade(gold[r["id"]], r).values())))
    print("| 지표 | " + " | ".join(labels) + " |\n|---|" + "---|" * len(labels))
    for name in dict.fromkeys(k for col in columns for k in col):
        print(f"| {name} | " + " | ".join(col.get(name, "-") for col in columns) + " |")
    print("\n" + "\n".join(failures))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["retrieval", "e2e", "report"])
    parser.add_argument("labels", nargs="*")
    parser.add_argument("--label", default="run")
    parser.add_argument("--fresh", action="store_true")
    parser.add_argument("--only", help="이 글자로 시작하는 문항 ID만. 쉼표로 여러 개")
    parser.add_argument("--set", nargs="*", default=[], metavar="KEY=VALUE", help="[rag] 설정을 이번 실행만 바꾼다. 예: top_k=8")
    args = parser.parse_args()
    for pair in args.set:
        key, value = pair.split("=")
        CONFIG["rag"][key] = type(CONFIG["rag"][key])(value)
    if args.mode == "retrieval":
        run_retrieval()
    elif args.mode == "e2e":
        run_e2e(args.label, args.fresh, args.only)
    else:
        report(args.labels)
