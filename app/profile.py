"""프로필 입력 검증 (DB 없는 순수 함수). 저장 형식은 docs/SPEC.md 3-1절."""
import re

from app.codes import EDU, NCS, REGIONS

# 사용자 학력으로 고를 수 있는 값. R7010(학력무관)은 공고 조건이라 제외. 고졸·전문대졸 코드는 샘플에서 확인 못 함.
USER_EDU = {k: v for k, v in EDU.items() if k != "R7010"}
MAX_SKILLS, MAX_SKILL_LEN = 30, 50


def parse_skills(text: str) -> list[str]:
    """쉼표·줄바꿈으로 나눠 공백 정리, 대소문자 무시 중복 제거(처음 쓴 표기 유지)."""
    seen, out = set(), []
    for s in re.split(r"[,\n]", text or ""):
        s = " ".join(s.split())
        if s and s.casefold() not in seen:
            seen.add(s.casefold())
            out.append(s)
    if len(out) > MAX_SKILLS or any(len(s) > MAX_SKILL_LEN for s in out):
        raise ValueError(f"보유 자격증·스킬은 {MAX_SKILLS}개, 항목당 {MAX_SKILL_LEN}자까지 입력할 수 있습니다.")
    return out


def parse_profile(name: str, major: str, ncs: list[str], regions: list[str], edu: str, skills: str) -> dict:
    """폼 값 → {"name","major","desired_fields","skills"}. 잘못된 값은 ValueError(화면에 보여 줄 한국어 메시지)."""
    name, major = (name or "").strip(), (major or "").strip()
    if not 1 <= len(name) <= 100 or len(major) > 100:
        raise ValueError("이름은 1~100자, 전공은 100자 이하로 입력하세요.")
    ncs = list(dict.fromkeys(ncs))
    regions = list(dict.fromkeys(regions))
    if not ncs:
        raise ValueError("희망 직무를 하나 이상 선택하세요.")
    if any(c not in NCS for c in ncs) or any(c not in REGIONS for c in regions):
        raise ValueError("목록에 없는 직무·지역 코드입니다.")
    if edu not in USER_EDU:
        raise ValueError("학력을 선택하세요.")
    return {"name": name, "major": major or None,
            "desired_fields": {"ncs": ncs, "regions": regions, "edu": edu},
            "skills": parse_skills(skills)}
