"""B-8 ~ B-10: schedule, dispatch and console/SNS transport."""
from datetime import timedelta, datetime
from app.role_b_config import today_kst, utc_now, setting, KST
from app.role_b_db import transaction

STATE_KIND = {"reissue_needed": "reissue_reminder", "retest_needed": "retest_reminder"}
KIND_LABEL = {"deadline_d3": "공고 마감 3일 전", "deadline_d1": "공고 마감 1일 전",
              "reissue_reminder": "서류 재발급 필요", "retest_reminder": "어학시험 재응시 필요"}

def planned_deadlines(deadline, today):
    if not deadline:
        return {}
    return {kind: day for kind, delta in (("deadline_d3", 3), ("deadline_d1", 1))
            if (day := deadline - timedelta(days=delta)) >= today}

def reminder_date(deadline, today):
    day = today + timedelta(days=1)
    return day if deadline is None or day < deadline else None

def _insert(cur, app, kind, day):
    key = f'{app["id"]}:{kind}:{day.isoformat()}'
    # Do not hide unrelated SQL errors. Duplicate key is the only no-op.
    cur.execute("""INSERT INTO notifications(user_id,application_id,kind,send_on,dedup_key)
                   VALUES (%s,%s,%s,%s,%s)
                   ON DUPLICATE KEY UPDATE id=id""",
                (app["user_id"], app["id"], kind, day, key))

def synchronize_notifications(cur, app, states, today, previous_states=()):
    app_id = app["id"]
    cur.execute("SELECT * FROM notifications WHERE application_id=%s FOR UPDATE", (app_id,))
    rows = cur.fetchall()
    if app["status"] != "active":
        cur.execute("DELETE FROM notifications WHERE application_id=%s AND sent_at IS NULL", (app_id,))
        return
    deadline = app["deadline"]
    # Cancel obsolete deadline reminders, and reminders for issues which are resolved.
    deadlines = planned_deadlines(deadline, today)
    needed = {STATE_KIND[s] for s in states if s in STATE_KIND}
    existing = set()
    previously_needed = {STATE_KIND[s] for s in previous_states if s in STATE_KIND}
    for row in rows:
        kind = row["kind"]
        day = row["send_on"]
        keep = (kind in deadlines and day == deadlines[kind]) or (
            kind in needed and (deadline is None or day < deadline))
        if row["sent_at"] is None and not keep:
            cur.execute("DELETE FROM notifications WHERE id=%s", (row["id"],))
        elif keep and (row["sent_at"] is None or kind in previously_needed or kind in deadlines):
            existing.add(kind)
    for kind, day in deadlines.items():
        _insert(cur, app, kind, day)
    # One reminder per kind during a continuous issue. A resolved issue
    # can later reopen; previously sent notifications remain in history.
    for kind in needed - existing:
        day = reminder_date(deadline, today)
        if day:
            _insert(cur, app, kind, day)

def reschedule_reissue(cur, app, day, today):
    """Optional user action from ROLE_B.md; default automatic reminder is next day."""
    if app["status"] != "active" or day <= today or (app["deadline"] and day >= app["deadline"]):
        raise ValueError("재발급 알림은 내일 이후이며 마감일 이전이어야 합니다.")
    cur.execute("SELECT id FROM checklist_items WHERE application_id=%s AND state='reissue_needed' LIMIT 1", (app["id"],))
    if not cur.fetchone():
        raise ValueError("재발급이 필요한 서류가 없습니다.")
    cur.execute("""SELECT id,sent_at FROM notifications WHERE application_id=%s
                   AND kind='reissue_reminder' AND send_on=%s FOR UPDATE""", (app["id"], day))
    row = cur.fetchone()
    if row and row["sent_at"]:
        raise ValueError("해당 날짜의 재발급 알림은 이미 발송되었습니다.")
    cur.execute("""DELETE FROM notifications WHERE application_id=%s AND kind='reissue_reminder'
                   AND sent_at IS NULL AND send_on<>%s""", (app["id"], day))
    _insert(cur, app, "reissue_reminder", day)

def mail_lines(row, label, base_url):
    """메일 본문(콘솔 시뮬레이션과 SNS 공통). 받는 사람은 이름만 쓰고 이메일 주소는 넣지 않는다."""
    deadline = row.get("deadline")
    return [
        f"받는 사람: {row.get('recipient_name') or '사용자'} 님",
        f"제목: [스펙박스] {label} — {row['title']}",
        f"{row['company']} 공고{f' (마감 {deadline})' if deadline else ''}의 제출서류 알림입니다.",
        f"확인하기: {base_url}/applications/{row['application_id']}",
        "제출서류는 공고문을 기준으로 확인하세요.",
    ]

def render_mail(row, label, base_url):
    """로컬 발송 시뮬레이션용(콘솔)."""
    return "\n".join(["---------- [메일 시뮬레이션] ----------", *mail_lines(row, label, base_url),
                      f"(dedup_key={row['dedup_key']})", "--------------------------------------"])

def send_message(row):
    label = KIND_LABEL[row["kind"]]
    message = f"SpecBox: {label} — {row['company']} / {row['title']}"
    mode = setting("NOTIFY_MODE", "console")
    if mode == "console":
        print(render_mail(row, label, setting("APP_BASE_URL", "http://localhost:8000")), flush=True)
    elif mode == "sns":
        import boto3
        topic = setting("SNS_TOPIC_ARN", setting("B_SNS_TOPIC_ARN"))
        if not topic:
            raise RuntimeError("SNS_TOPIC_ARN 설정 필요")
        if setting("B_ALLOW_DEMO_SNS") != "1":
            raise RuntimeError("SNS 공용 토픽은 시연 전용입니다. B_ALLOW_DEMO_SNS=1 필요")
        # SNS Subject는 ASCII만 허용되어 고정 문구를 쓰고, 한글 상세는 본문(Message)에 둔다.
        boto3.client("sns", region_name=setting("AWS_DEFAULT_REGION", "us-east-1")).publish(
            TopicArn=topic, Subject="SpecBox reminder",
            Message="\n".join([message, "", *mail_lines(row, label, setting("APP_BASE_URL", "http://localhost:8000"))]))
    else:
        raise ValueError("NOTIFY_MODE must be console or sns")

def dispatch_due(force=False, application_id=None):
    """오늘 보낼 알림 발송. application_id를 주면 그 지원 건 것만(시연·테스트가 다른 알림을 소진하지 않게)."""
    now = datetime.now(KST)
    day = now.date()
    if now.hour < 9 and not force:
        return 0
    count = 0
    with transaction() as cur:
        cur.execute("""SELECT n.id FROM notifications n JOIN applications a ON a.id=n.application_id
                       WHERE n.sent_at IS NULL AND n.send_on=%s AND a.status='active'
                         AND (%s IS NULL OR n.application_id=%s)
                       ORDER BY n.id""", (day, application_id, application_id))
        ids = [row["id"] for row in cur.fetchall()]
    for notif_id in ids:
        with transaction() as cur:
            # Lock user first, same lock order as checklist updates.
            cur.execute("SELECT user_id FROM notifications WHERE id=%s", (notif_id,))
            owner = cur.fetchone()
            if not owner:
                continue
            from app.role_b_db import lock_user
            lock_user(cur, owner["user_id"])
            cur.execute("""SELECT n.*,p.org_name AS company,p.title,p.deadline,u.name AS recipient_name
                           FROM notifications n
                           JOIN applications a ON a.id=n.application_id
                           JOIN postings p ON p.id=a.posting_id
                           JOIN users u ON u.id=n.user_id
                           WHERE n.id=%s AND n.sent_at IS NULL AND n.send_on=%s
                             AND a.status='active' FOR UPDATE""", (notif_id, day))
            row = cur.fetchone()
            if row:
                send_message(row)
                cur.execute("UPDATE notifications SET sent_at=%s WHERE id=%s", (utc_now(), notif_id))
                count += 1
    return count

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true", help="시연 시 09:00 제한만 무시")
    args = parser.parse_args()
    print(f"발송 완료: {dispatch_due(args.force)}건")
