-- 기존 DB에 processing_metadata 컬럼이 없을 때만 한 번 실행. 원본 파일과 기존 행은 변경하지 않는다.
ALTER TABLE documents ADD COLUMN processing_metadata JSON NULL;
