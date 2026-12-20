import unittest
from datetime import date
from app.checklist import judge_item, months_before, required_items, doc_exam

BASE = date(2026, 12, 31)

def doc(id=1, kind="resume", **kw):
    return dict(id=id, doc_type=kind, **kw)

class ChecklistTests(unittest.TestCase):
    def test_month_end(self):
        self.assertEqual(months_before(date(2024,5,31),3),date(2024,2,29))
        self.assertEqual(months_before(date(2025,5,31),3),date(2025,2,28))
        self.assertEqual(months_before(date(2026,1,31),3),date(2025,10,31))
    def test_resume(self):
        self.assertEqual(judge_item({"doc_type":"resume"},[],BASE),("missing",None))
        self.assertEqual(judge_item({"doc_type":"resume"},[doc(1)],BASE),("ready",1))
    def test_cert_date(self):
        item={"doc_type":"graduation_expected","rule":{"issued_within_months":3}}
        old=doc(1,"graduation_expected",issued_on=date(2026,9,29))
        valid=doc(2,"graduation_expected",issued_on=date(2026,9,30))
        recent=doc(3,"graduation_expected",issued_on=date(2026,11,1))
        self.assertEqual(judge_item(item,[old],BASE),("reissue_needed",1))
        self.assertEqual(judge_item(item,[old,valid],BASE),("ready",2))
        self.assertEqual(judge_item(item,[old,valid,recent],BASE),("ready",3))
        self.assertEqual(judge_item(item,[doc(4,"graduation_expected")],BASE),("reissue_needed",4))
    def test_english(self):
        item={"doc_type":"english_score","rule":{"any_of":[{"test":"TOEIC","min":700}]}}
        old=doc(1,"english_score",title="[TOEIC] 점수",score_value="900",expires_on=date(2026,12,30))
        low=doc(2,"english_score",title="[TOEIC] 점수",score_value="699",expires_on=date(2027,3,1))
        good=doc(3,"english_score",title="[TOEIC] 점수",score_value="700",expires_on=BASE)
        wrong=doc(4,"english_score",title="[TOEFL] 점수",score_value="100",expires_on=BASE)
        self.assertEqual(judge_item(item,[old],BASE),("retest_needed",1))
        self.assertEqual(judge_item(item,[low],BASE),("retest_needed",2))
        self.assertEqual(judge_item(item,[wrong],BASE),("missing",None))
        self.assertEqual(judge_item(item,[old,low,good,wrong],BASE),("ready",3))
    def test_speaking_or(self):
        item={"doc_type":"english_speaking","rule":{"any_of":[{"test":"OPIc","min":"IM2"},{"test":"TOEIC_SPEAKING","min":"IM3"}]}}
        low=doc(1,"english_speaking",title="[OPIC] 성적",score_value="IM1",expires_on=BASE)
        good=doc(2,"english_speaking",title="[TOEIC_SPEAKING] 성적",score_value="IH",expires_on=BASE)
        self.assertEqual(judge_item(item,[low],BASE),("retest_needed",1))
        self.assertEqual(judge_item(item,[low,good],BASE),("ready",2))
    def test_certificate_other(self):
        item={"doc_type":"certificate","rule":{"name":"정보처리기사 자격증 사본"}}
        self.assertEqual(judge_item(item,[doc(1,"certificate",title="정보처리기사")],BASE),("ready",1))
        self.assertEqual(judge_item(item,[doc(1,"certificate",title="운전면허")],BASE),("missing",None))
        self.assertEqual(judge_item({"doc_type":"other"},[doc(1,"other")],BASE),("missing",None))
    def test_no_rule_and_unknown(self):
        self.assertEqual(required_items('[{"doc_type":"unrecognized"}]')[0]["doc_type"],"other")
        self.assertEqual(doc_exam({"title":"TOEIC Speaking 성적"}),"TOEIC_SPEAKING")
        self.assertEqual(judge_item({"doc_type":"english_score"},[doc(1,"english_score",title="[TOEIC] 성적",score_value="800",expires_on=BASE)],BASE),("ready",1))
