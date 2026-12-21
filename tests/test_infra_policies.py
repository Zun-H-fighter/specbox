"""원본 버킷 정책 템플릿이 SPEC 5-4의 의도(읽기=Processing, 쓰기=Service 외 거부)를 유지하는지."""
import json
from pathlib import Path

TMPL = Path(__file__).resolve().parent.parent / "infra/policies/originals-bucket.json.tmpl"


def _render():
    s = TMPL.read_text(encoding="utf-8").replace("__BUCKET__", "b").replace("__PROC_VPCE__", "vpce-proc").replace("__SVC_VPCE__", "vpce-svc")
    return json.loads(s)


def test_정책은_유효한_JSON이고_치환_자리가_남지_않는다():
    assert "__" not in json.dumps(_render())


def test_읽기는_processing_쓰기는_service_외_거부():
    st = {s["Sid"]: s for s in _render()["Statement"]}
    r, w = st["DenyReadExceptProcessing"], st["DenyWriteExceptService"]
    assert r["Effect"] == w["Effect"] == "Deny"
    assert r["Action"] == "s3:GetObject" and r["Condition"]["StringNotEquals"]["aws:SourceVpce"] == "vpce-proc"
    assert w["Action"] == "s3:PutObject" and w["Condition"]["StringNotEquals"]["aws:SourceVpce"] == "vpce-svc"
