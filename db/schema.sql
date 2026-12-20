CREATE TABLE users (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  email VARCHAR(255) NOT NULL UNIQUE,
  name VARCHAR(100) NOT NULL,
  major VARCHAR(100),
  desired_fields JSON,                             -- 객체 {"ncs": ["R600020"], "regions": ["R3012"], "edu": "R7050"}
  skills JSON,                                     -- 보유 자격증·키워드 문자열 배열 ["정보처리기사", "Python"]
  -- 로그인 없이 데모 사용자를 고르는 방식이라 비밀번호 컬럼은 없다
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
) DEFAULT CHARSET = utf8mb4;

CREATE TABLE postings (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  source ENUM('alio', 'sample') NOT NULL,          -- alio = 공공기관 채용정보 API, sample = 손으로 넣은 공고
  source_id BIGINT NOT NULL,                       -- recrutPblntSn (공시 일련번호)
  org_name VARCHAR(100) NOT NULL,                  -- instNm
  title VARCHAR(300) NOT NULL,                     -- recrutPbancTtl
  source_url VARCHAR(500),                         -- srcUrl (원문 공고로 이동 버튼)
  opened_on DATE,                                  -- pbancBgngYmd
  deadline DATE,                                   -- pbancEndYmd
  headcount INT,                                   -- recrutNope
  ncs_codes VARCHAR(200),                          -- ncsCdLst 'R600011,R600020'
  ncs_names VARCHAR(300),                          -- ncsCdNmLst '경비.청소,정보통신'
  region_codes VARCHAR(200),                       -- workRgnLst
  edu_codes VARCHAR(100),                          -- acbgCondLst
  hire_type_codes VARCHAR(100),                    -- hireTypeLst
  recrut_se VARCHAR(10),                           -- recrutSe (R2010 신입)
  qualification_raw TEXT,                          -- aplyQlfcCn 응시자격
  preference_raw TEXT,                             -- prefCn 우대사항 원문
  preference_tags VARCHAR(500),                    -- prefCondCn 우대 대상 요약
  process_raw TEXT,                                -- scrnprcdrMthdExpln 전형 방법
  files JSON,                                      -- 첨부파일 [{name, type(A/B/C/Z), url}]
  required_docs JSON,                              -- 제출서류 자동 후보 (팀 문서 양식)
  keywords JSON,                                   -- 키워드 칩
  raw_json JSON NOT NULL,                          -- API 원문 통째로
  collected_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uq_postings_source (source, source_id),
  INDEX idx_postings_deadline (deadline)
) DEFAULT CHARSET = utf8mb4;

CREATE TABLE recommendations (
  user_id BIGINT NOT NULL,
  posting_id BIGINT NOT NULL,
  score DECIMAL(5, 4) NOT NULL,
  matched_keywords JSON,                           -- 근거 객체 {"keywords": [], "ncs": [], "regions": [], "edu_ok": bool, "penalized": bool}
  computed_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (user_id, posting_id),
  FOREIGN KEY (user_id) REFERENCES users (id),
  FOREIGN KEY (posting_id) REFERENCES postings (id)
) DEFAULT CHARSET = utf8mb4;

CREATE TABLE documents (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  user_id BIGINT NOT NULL,
  doc_type ENUM('resume', 'enrollment', 'graduation', 'graduation_expected', 'transcript',
                'english_score', 'english_speaking', 'certificate', 'portfolio', 'other') NOT NULL,
  title VARCHAR(200) NOT NULL,
  issued_on DATE,
  expires_on DATE,
  score_value VARCHAR(20),
  s3_key VARCHAR(500),
  link_url VARCHAR(500),
  processing_metadata JSON NULL,  -- Processing 검증 결과(크기·확장자·PDF 페이지 수)
  uploaded_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (user_id) REFERENCES users (id)
) DEFAULT CHARSET = utf8mb4;

CREATE TABLE applications (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  user_id BIGINT NOT NULL,
  posting_id BIGINT NOT NULL,
  status ENUM('active', 'submitted', 'closed') NOT NULL DEFAULT 'active',
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY uq_applications (user_id, posting_id),
  FOREIGN KEY (user_id) REFERENCES users (id),
  FOREIGN KEY (posting_id) REFERENCES postings (id)
) DEFAULT CHARSET = utf8mb4;

CREATE TABLE checklist_items (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  application_id BIGINT NOT NULL,
  doc_type ENUM('resume', 'enrollment', 'graduation', 'graduation_expected', 'transcript',
                'english_score', 'english_speaking', 'certificate', 'portfolio', 'other') NOT NULL,
  label VARCHAR(200) NOT NULL,                     -- 화면에 보이는 이름
  `rule` JSON,
  origin ENUM('auto', 'user') NOT NULL DEFAULT 'auto',   -- auto = required_docs에서 복사, user = 사용자가 추가
  optional BOOLEAN NOT NULL DEFAULT FALSE,         -- 해당자만 (가점 증빙 등)
  evidence TEXT,                                   -- 자동 후보의 근거 문장
  document_id BIGINT,
  state ENUM('ready', 'missing', 'reissue_needed', 'retest_needed', 'excluded') NOT NULL DEFAULT 'missing',
  FOREIGN KEY (application_id) REFERENCES applications (id),
  FOREIGN KEY (document_id) REFERENCES documents (id)
) DEFAULT CHARSET = utf8mb4;

CREATE TABLE notifications (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  user_id BIGINT NOT NULL,
  application_id BIGINT NOT NULL,
  kind ENUM('deadline_d3', 'deadline_d1', 'reissue_reminder', 'retest_reminder') NOT NULL,
  send_on DATE NOT NULL,
  sent_at DATETIME,
  dedup_key VARCHAR(100) NOT NULL UNIQUE,
  FOREIGN KEY (user_id) REFERENCES users (id),
  FOREIGN KEY (application_id) REFERENCES applications (id)
) DEFAULT CHARSET = utf8mb4;
