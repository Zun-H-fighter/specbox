# B 변경 파일 범위 (2026-12-20)

최신 친구 코드 기준: 7f75d2397056cb53621c509c121511e8a513387f.

B의 app/checklist.py는 자격증 판정, 입력 검사와 exclude_item 호환 함수만 보완했다. 기존 progress, reconcile, set_excluded, 사용자 추가/제외 동작은 유지했다.

수정하지 않은 파일: tests/test_role_b_web.py, app/main.py, app/auth.py, app/web.py, app/web_apps.py, app/role_b_templates/application.html, posting_info.html, posting.html, base.html, theme.css, collector/, app/profile.py, app/recs.py, worker/jobs/ingest.py, worker/jobs/recommend.py, common/, infra/. 이전 B ZIP을 덮어쓰지 않는다.

공용 변경: worker/main.py (기존 핸들러 보존+SQS 처리), worker/jobs/b_jobs.py (알림 인터페이스 연결), db/schema.sql (nullable 메타데이터 열), requirements.txt (pypdf), docs/SPEC.md (해당 열 데이터 계약), docs/WORKLOG.md. test_application_flow.py의 임시 환경설정만 변경.
나머지는 B 담당 코드와 B 검증/운영 문서다. 공동 RDS에 스키마를 적용하거나 AWS 배포하기 전에 팀원에게 공유한다.

Git 저장소에 반영할 때는 최신 feat/collector를 먼저 받아 새 작업 브랜치에 적용하고 git diff로 수정 경계를 검토한다. 전체 ZIP을 기존 develop 브랜치 위에 무조건 덮어쓰거나 강제 푸시하지 않는다. 환경변수·실제 파일·가상환경은 커밋하지 않는다.

실행 및 테스트는 ROLE_B_RUN.md 참고.
