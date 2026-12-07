"""근거 검색: 색인된 문서에서 찾기만 한다. 수집·색인은 rag/collect.py."""
import numpy as np
from langchain_chroma.vectorstores import maximal_marginal_relevance
from langchain_core.documents import Document

from config import CONFIG
from domain.prompts import ask_json, parse_selected, select_messages


def select_stations(llm, station_meta, condition: str, k: int = 15) -> list[str]:
    """자연어 조건에 맞는 지점: 지점 프로필 유사도 상위 k곳 → 프롬프트2가 조건에 맞는 곳만 고른다."""
    docs = station_meta.similarity_search(condition, k=k)
    items = [(i, d.metadata.get("name", d.id), " ".join(d.page_content.splitlines()[:2])) for i, d in enumerate(docs, 1)]
    picked = ask_json(llm, select_messages("stations", items, condition),
                      lambda text: parse_selected(text, set(range(1, len(docs) + 1))))
    return [docs[i - 1].id for i in picked or []]


def embed_queries(store, plan) -> dict[tuple[str, str], list[float]]:
    """계획의 검색어 전부를 요청 한 번으로 임베딩한다 → {(출처, 검색어): 벡터}."""
    pairs = [(source, query) for source, queries in plan.queries.items() for query in queries]
    return dict(zip(pairs, store.embeddings.embed_documents([query for _, query in pairs]))) if pairs else {}


def search_docs(store, stn: str, plan) -> list[Document]:
    """검색어가 있는 출처마다 이 지점이 모은 문서와 공통 문서에서만 찾는다.

    max_distance보다 먼 청크는 버리고, 검색어별 결과를 순위대로 번갈아 합쳐 top_k개까지 담는다.
    search_type이 mmr이면 거리 상한 안에 든 후보(최대 fetch_k개) 가운데서 MMR로 고른다.
    """
    rag = CONFIG["rag"]
    mmr = rag["search_type"] == "mmr"
    ranked = []
    for (source, _), vector in embed_queries(store, plan).items():
        where = {"$and": [{"source_type": source}, {"stn": {"$in": [stn, "common"]}}]}
        scored = store.similarity_search_by_vector_with_relevance_scores(
            vector, k=rag["fetch_k"] if mmr else rag["top_k"], filter=where)
        docs = [doc for doc, distance in scored if distance <= rag["max_distance"]]
        if mmr and docs:
            got = store.get(ids=[doc.id for doc in docs], include=["embeddings"])
            vectors = dict(zip(got["ids"], got["embeddings"]))
            picked = maximal_marginal_relevance(np.array(vector, dtype=np.float32), [vectors[doc.id] for doc in docs],
                                                k=rag["top_k"])
            docs = [doc for i, doc in enumerate(docs) if i in picked]
        ranked.append(docs)
    merged, seen = [], set()
    for rank in range(rag["top_k"]):
        for docs in ranked:
            if rank < len(docs) and docs[rank].id not in seen and len(merged) < rag["top_k"]:
                seen.add(docs[rank].id)
                merged.append(docs[rank])
    return merged
