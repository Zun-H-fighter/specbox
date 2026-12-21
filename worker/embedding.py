"""P1-A6: 임베딩 재순위. 규칙 점수(P0-A5)에 '프로필 문장 vs 공고 문장' 코사인 유사도를 0.3 가중으로 합산한다.

최종 = (1 - W_EMBED) × 규칙 점수 + W_EMBED × max(0, 코사인).   (음수 유사도는 0으로 자른다)
- 순수 함수(profile_sentence, posting_sentence, cosine, blend)는 모델 없이 pytest로 검증한다.
- 모델(paraphrase-multilingual-MiniLM-L12-v2, CPU)은 load_encoder()에서만 지연 import한다 → EMBEDDING_MODE=off(기본)면 torch가 없어도 돈다.
- AWS: Processing VPC에는 NAT가 없어 모델을 내려받을 수 없다 → Worker AMI를 굽는 단계(Service private, NAT 경유)에서 미리 받아 둔다(HF_HOME=/opt/specbox-models).
"""
import math
import os

from app.codes import NCS

W_EMBED = 0.3
MODEL_NAME = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
POSTING_TEXT_LIMIT = 400      # 응시자격 원문은 길어서 앞부분만 쓴다(모델 입력 한도 128토큰 안팎)


def enabled() -> bool:
    return os.environ.get("EMBEDDING_MODE", "off").strip().lower() == "on"


def profile_sentence(user: dict) -> str:
    """사용자 프로필 → 한 문장. 전공·보유 자격/키워드·희망 분야명을 이어 붙인다(이메일·이름 등 개인정보는 쓰지 않는다)."""
    parts = []
    if user.get("major"):
        parts.append(f"전공 {user['major']}")
    skills = user.get("skills") or []
    if skills:
        parts.append("보유 " + ", ".join(map(str, skills)))
    # users.desired_fields는 NCS 코드(["R600020"])로 저장돼 있다 → 사람이 읽는 분야명으로 바꿔 문장에 넣는다.
    names = [NCS.get(c, c) for c in (user.get("desired_fields") or {}).get("ncs") or []]
    if names:
        parts.append("희망 분야 " + ", ".join(map(str, names)))
    return ". ".join(parts)


def posting_sentence(p: dict) -> str:
    parts = [p.get("title") or ""]
    # 분야명(ncs_names)은 일부러 쓰지 않는다: NCS는 규칙 점수가 이미 반영하고, 시설미화 공고의 분야명에 '정보통신'이 섞여 있어(API 특성) 오탐이 임베딩으로 번진다.
    q = (p.get("qualification_raw") or "").strip()
    if q:
        parts.append(" ".join(q.split())[:POSTING_TEXT_LIMIT])
    return ". ".join(x for x in parts if x)


def cosine(a, b) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def blend(rule_score: float, sim: float, weight: float = W_EMBED) -> float:
    """규칙 점수와 유사도를 합산해 0~1로 자른다."""
    return round(min(1.0, max(0.0, (1 - weight) * rule_score + weight * max(0.0, sim))), 4)


def load_encoder():
    """문장 목록 → 벡터 목록 함수를 돌려준다. 모델 로드는 느리므로 배치당 한 번만 호출할 것."""
    from sentence_transformers import SentenceTransformer     # 지연 import (off일 때 불필요)
    model = SentenceTransformer(MODEL_NAME, device="cpu")
    return lambda texts: model.encode(list(texts), batch_size=32, normalize_embeddings=True, show_progress_bar=False).tolist()
