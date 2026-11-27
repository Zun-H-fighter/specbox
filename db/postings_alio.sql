-- postings 테이블을 공공기관 채용정보(alio) 기준으로 교체
-- 기존 고용24 전용 컬럼(jobs_cd, enter_tp_cd, submit_doc_raw, deadline_raw)은 제거
-- 로컬에서는 db/schema.sql의 postings 부분을 이걸로 바꾸고 docker compose down -v && up -d

DROP TABLE IF EXISTS postings;  -- 로컬 전용! RDS에서는 쓰지 말 것

CREATE TABLE postings (
  id                BIGINT AUTO_INCREMENT PRIMARY KEY,
  source            ENUM('alio','manual') NOT NULL,       -- manual = 손으로 만든 샘플
  source_id         BIGINT NOT NULL,                       -- recrutPblntSn
  dedup_key         VARCHAR(64) NOT NULL UNIQUE,           -- 'alio:307319'
  org_name          VARCHAR(100) NOT NULL,                 -- instNm
  title             VARCHAR(300) NOT NULL,                 -- recrutPbancTtl
  source_url        VARCHAR(500),                          -- srcUrl (원문 이동 버튼)
  opened_on         DATE,                                  -- pbancBgngYmd
  deadline          DATE,                                  -- pbancEndYmd
  headcount         INT,                                   -- recrutNope
  ncs_codes         VARCHAR(200),                          -- 'R600011,R600020'
  ncs_names         VARCHAR(300),                          -- '경비.청소,정보통신'
  region_codes      VARCHAR(200),
  edu_codes         VARCHAR(100),
  hire_type_codes   VARCHAR(100),
  recrut_se         VARCHAR(10),                           -- R2010 신입
  qualification_raw TEXT,                                  -- aplyQlfcCn
  preference_raw    TEXT,                                  -- prefCn
  preference_tags   VARCHAR(500),                          -- prefCondCn
  process_raw       TEXT,                                  -- scrnprcdrMthdExpln
  files_json        JSON,                                  -- 공고문/입사지원서/직무기술서 링크
  required_docs     JSON,                                  -- 자동 추출 후보 (팀 문서 형식)
  keywords          JSON,                                  -- 키워드 칩
  raw_json          JSON NOT NULL,                         -- 원문 통째로
  created_at        DATETIME DEFAULT CURRENT_TIMESTAMP,
  updated_at        DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  INDEX idx_deadline (deadline)
) DEFAULT CHARSET = utf8mb4;
