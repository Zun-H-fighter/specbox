# 작업 로그

형식은 `CLAUDE.md` 8절. 보고서의 "구현 과정"·"트러블슈팅" 절 재료다.

## ~2026-11 설계와 주제 확정 (요약)
- 주제 변천: 이미지 리사이징 → 썸네일 추천 → CCTV 비식별화 → 취준생 서류 금고 → **스펙박스(공고 추천 + 제출서류 체크리스트)**. 교수님 승인(2026-11-06).
- 인프라 단순화: Shared VPC(로그용)와 Transit Gateway 제거. 3 VPC + Peering 2개로 확정.
- Auto Scaling 근거 수정: "채용 시즌 사용자 트래픽" 전제를 교수님이 반려 → **매일 배치(수집·추천·알림)** 기준으로 변경.

## 2026-11-27 데이터 소스 전환
- 고용24 OPEN-API(채용정보 목록·상세, 공통코드)가 모두 `개인회원은 사용할 수 없는 OPEN-API입니다.` 응답.
- 공공데이터포털 「재정경제부_공공기관 채용정보 조회서비스」(15125273)로 전환. 자동승인, JSON, 이용허락범위 제한 없음.
- 결과: 서비스 대상이 공공기관 취준생으로 좁아짐. 제출서류 전용 필드가 없어 "자동 후보 + 사용자 보정" 방식으로 변경, `checklist_items`에 `label/origin/optional/evidence`, 상태 `excluded` 추가.
- [x] 캡처: `docs/evidence/trouble_shooting/API_ERROR.png`, `API_신청.png`, `API_alio_test.png`

### 트러블슈팅
- `.env`에 키가 있는데 "없음" → venv 비활성으로 python-dotenv 미설치 상태였음. 절대 경로로 `.env` 로드하도록 수정.
- 스키마 파일 없이 compose up → Docker가 `schema.sql`을 디렉터리로 만들어 DB 기동 실패. `down -v` 후 파일 생성.

## 2026-12-01 수집기 A-0~A-7
- A-3~5: `clean_text`(`\r\n` 통일, 줄머리 `0 `→`•`, `re.M`), `parse_ymd`(응답 YYYYMMDD ↔ 요청 YYYY-MM-DD 불일치), `to_posting`.
- A-6~7: 제출서류 후보 추출. sn=307319 → 자격증 13개(택1), 경력증명서, 취업지원대상자 증명서(해당자).
- A-0~2: API 호출 2단계 검사(HTTP 상태 + body `resultCode`), 네트워크 에러만 재시도, 목록 페이지 수집(9건·1회), 상세(첨부 4개).
- 확인: 목록 응답의 `files`/`steps`는 빈 배열 → 증분 수집(새 sn만 상세) 결정.

### 트러블슈팅
- 자격증 정규식이 소제목 `[전기·기계·통신기사-기계분야]`의 "통신기사", 분류 라벨 `(산업기사)`의 "산업기사"를 잡음 → findall 전에 `(...)`·`[...]` 제거.
- `졸업(예정)증명서`가 graduation_expected와 graduation 규칙에 동시 매칭 → graduation_expected가 있으면 graduation 건너뜀.
- `resultCode`를 문자열 `"200"`과 비교해 성공 응답도 실패 처리 → 실제 값은 정수. `str()`로 맞춰 비교.
- 페이지 테스트 중 IndexError → 테스트 코드에서 page 변수를 잘못 바꾼 실수.
