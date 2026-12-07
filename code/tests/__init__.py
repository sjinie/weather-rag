from config import CONFIG

# 가짜 임베딩은 거리가 실제 임베딩과 달라, 거리 상한은 그것만 보는 테스트에서 따로 건다
CONFIG["rag"]["max_distance"] = float("inf")
