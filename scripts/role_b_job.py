"""Create, run locally, or enqueue the agreed SQS job envelope."""
import argparse
import json
from app.role_b_jobs import make_job, enqueue
from worker.role_b_sqs import handle

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("job_type", choices=["process_document", "send_notifications"])
    parser.add_argument("--user-id", type=int)
    parser.add_argument("--document-id", type=int)
    parser.add_argument("--demo-fail", action="store_true")
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--run", action="store_true", help="local Processing worker test")
    target.add_argument("--enqueue", action="store_true", help="send to configured B SQS queue")
    args = parser.parse_args()
    payload = {}
    if args.job_type == "process_document":
        if args.demo_fail:
            payload = {"demo_fail": True}
        elif args.user_id and args.document_id:
            payload = {"user_id": args.user_id, "document_id": args.document_id}
        else:
            parser.error("process_document requires --user-id and --document-id, or --demo-fail")
    elif args.demo_fail:
        parser.error("--demo-fail is only for process_document")
    job = make_job(args.job_type, payload)
    if args.enqueue:
        print("SQS MessageId:", enqueue(args.job_type, payload))
    elif args.run:
        print(handle(json.dumps(job)))
    else:
        print(json.dumps(job, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
