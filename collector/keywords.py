"""키워드 사전 (P0-A4). IT 기술·자격증·어학 위주의 작은 사전.

(표시 이름, 정규식) 목록. 정규식 없이 이름만 쓰면 이름 그대로 찾는다.
영문 토큰은 앞뒤가 영문자가 아닐 때만 맞는다(예: SQL이 SQLD에 걸리지 않게).
사회형평(취업지원대상자·장애인 등) 문구는 일부러 넣지 않는다.
"""
KEYWORD_DICT: list[tuple[str, str | None]] = [
    # 기술
    ("Python", r"python|파이썬"), ("Java", r"java|자바"), ("C++", r"c\+\+"), ("JavaScript", r"javascript|자바스크립트"),
    ("SQL", None), ("데이터베이스", r"데이터베이스|DBMS|\bDB\b"), ("리눅스", r"linux|리눅스"),
    ("AWS", None), ("클라우드", r"클라우드|cloud"), ("네트워크", r"네트워크|network"),
    ("정보보안", r"정보보안|사이버\s*보안|보안관제"), ("서버", r"서버"), ("시스템 운영", r"시스템\s*(?:운영|관리)"),
    ("웹 개발", r"웹\s*개발|웹\s*프로그래밍"), ("앱 개발", r"앱\s*개발|모바일\s*앱"),
    ("빅데이터", r"빅\s*데이터"), ("데이터 분석", r"데이터\s*분석"), ("인공지능", r"인공지능|\bAI\b"),
    ("머신러닝", r"머신러닝|machine learning|딥러닝"), ("IoT", r"\bIoT\b|사물인터넷"),
    ("전산", r"전산"), ("정보화", r"정보화|정보시스템"), ("소프트웨어", r"소프트웨어|\bSW\b"),
    ("DevOps", r"devops"), ("Docker", None), ("Kubernetes", r"kubernetes|k8s"),
    ("전자계산기", r"전자계산기"), ("통신", r"통신망|통신설비"),
    # 자격증
    ("정보처리기사", None), ("정보처리산업기사", None), ("정보보안기사", None), ("정보통신기사", None),
    ("네트워크관리사", None), ("리눅스마스터", None), ("SQLD", None), ("ADsP", None),
    ("컴퓨터활용능력", r"컴퓨터\s*활용\s*능력|컴활"), ("워드프로세서", None), ("전기기사", None),
    ("무선설비기사", None), ("빅데이터분석기사", None), ("정보시스템감리사", None),
    ("한국사능력검정", r"한국사\s*능력\s*검정"), ("CISSP", None), ("CCNA", None), ("AWS 자격증", r"AWS\s*(?:Certified|자격)"),
    # 어학
    ("TOEIC", r"toeic|토익(?!\s*스피킹)"), ("TOEIC Speaking", r"toeic\s*speaking|토익\s*스피킹"),
    ("OPIc", r"opic|오픽"), ("TOEFL", r"toefl|토플"), ("TEPS", r"teps|텝스"), ("JLPT", r"jlpt|일본어능력"),
]
