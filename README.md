# 스펙박스 (SpecBox)

> 공고를 고르면, 필요한 서류가 따라옵니다.

공공기관 취업 준비생에게 전공·희망 직무에 맞는 채용 공고를 추천하고, 공고에서 뽑은 제출서류 후보를 내 서류 금고와 대조해 준비할 서류와 마감 일정을 알려 주는 웹 서비스입니다.
전북대학교 클라우드컴퓨팅응용 수업의 비영리 학생 프로젝트입니다.

## 주요 기능 (MVP)
- 공공기관 채용공고 수집과 맞춤 공고 추천 (NCS·지역·학력 코드 필터 + 임베딩 재순위)
- 응시자격·NCS 직무 기반 키워드와 내 프로필 일치 표시
- 서류 금고 (증명서, 어학 성적, 자격증, 포트폴리오)
- 제출서류 체크리스트 (공고에서 자동 추출한 후보 + 사용자 보정)
- 마감·재발급·재응시 이메일 알림

## 인프라
AWS 멀티 VPC(Service, Processing, Data) + VPC Peering, ALB, Auto Scaling, SQS(+DLQ), RDS, S3(+버킷 정책·VPC Endpoint), SNS

## 로컬 실행
```bash
cp .env.example .env        # 수집기를 돌리려면 DATA_GO_KR_KEY 입력
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
docker compose up -d db     # MySQL 8 + db/schema.sql 자동 적용
uvicorn app.main:app --reload
```
스키마를 바꾼 뒤에는 `docker compose down -v && docker compose up -d db`로 DB를 새로 만듭니다.

## 폴더 구조
| 경로 | 내용 |
|---|---|
| `app/` | 웹 (FastAPI + Jinja2) |
| `collector/` | 공고 수집기, API 테스트 스크립트 |
| `db/schema.sql` | DB 스키마 |
| `docs/` | 역할 가이드, 보고서용 증거 캡처 |
| `samples/` | API 응답 원문 (파서 테스트용) |

## 팀
| 이름 | 담당 |
|---|---|
| 최준혁 | A: 공고 수집·추천·키워드, Worker Auto Scaling, 공통 인프라 |
| 이대복 | B: 서류 금고·체크리스트·알림, S3 정책·KMS·SNS·DLQ |

## 데이터 출처
공공데이터포털 「재정경제부_공공기관 채용정보 조회서비스」(data.go.kr 15125273). 공고 상세 화면에 출처와 원문 공고 링크를 표시합니다.

API 키는 `.env`에만 두고 커밋하지 않습니다.