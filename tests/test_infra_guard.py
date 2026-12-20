"""infra/common.sh 가드 검증 — 진짜 aws 대신 가짜 `aws`를 PATH 앞에 두고 실행한다(AWS에 아무것도 호출하지 않음)."""
import os
import re
import stat
import subprocess
from pathlib import Path

import pytest

INFRA = Path(__file__).resolve().parent.parent / "infra"
VOCLABS = "arn:aws:sts::111122223333:assumed-role/voclabs/user1"
PERSONAL = "arn:aws:iam::999988887777:user/me"


@pytest.fixture
def fake_aws(tmp_path):
    log = tmp_path / "calls.log"
    stub = tmp_path / "aws"
    stub.write_text(f'''#!/usr/bin/env bash
echo "profile=${{AWS_PROFILE:-}} key=${{AWS_ACCESS_KEY_ID:-}} token=${{AWS_SESSION_TOKEN:-}} region=${{AWS_DEFAULT_REGION:-}} args=$*" >> "{log}"
[[ "${{STUB_FAIL:-}}" == "1" ]] && exit 255
echo "${{STUB_ARN}}"
''')
    stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
    return tmp_path, log


def run(fake_aws, script="source infra/common.sh; echo PASSED", **env):
    d, _ = fake_aws
    e = {**os.environ, "PATH": f"{d}:{os.environ['PATH']}", **env}
    e.pop("AWS_PROFILE", None) if "AWS_PROFILE" not in env else None
    return subprocess.run(["bash", "-c", script], cwd=INFRA.parent, env=e, capture_output=True, text=True)


def test_랩_계정이면_통과하고_프로필은_specbox(fake_aws):
    r = run(fake_aws, STUB_ARN=VOCLABS, AWS_ACCESS_KEY_ID="AKIAPERSONAL", AWS_SESSION_TOKEN="tok")
    assert r.returncode == 0 and "PASSED" in r.stdout
    call = fake_aws[1].read_text()
    assert "profile=specbox" in call and "region=us-east-1" in call
    assert "key= " in call and "token= " in call           # 환경변수 자격증명은 지워진 채로 호출됨
    assert "sts get-caller-identity" in call


def test_랩이_아니면_종료(fake_aws):
    r = run(fake_aws, STUB_ARN=PERSONAL)
    assert r.returncode == 1 and "PASSED" not in r.stdout
    assert "❌ 랩 계정 아님" in r.stdout


def test_default나_다른_프로필은_aws를_부르기_전에_거부(fake_aws):
    for prof in ("default", "personal"):
        r = run(fake_aws, STUB_ARN=VOCLABS, AWS_PROFILE=prof)
        assert r.returncode == 1 and "AWS_PROFILE=specbox만 허용" in r.stdout and "PASSED" not in r.stdout
    assert not fake_aws[1].exists()                         # aws가 한 번도 호출되지 않았다


def test_자격증명_확인_실패도_종료(fake_aws):
    r = run(fake_aws, STUB_ARN=VOCLABS, STUB_FAIL="1")
    assert r.returncode == 1 and "자격증명 확인 실패" in r.stdout and "PASSED" not in r.stdout


def test_whoami는_계정번호와_세션이름을_출력하지_않는다(fake_aws):
    r = run(fake_aws, script="bash infra/whoami.sh", STUB_ARN=VOCLABS)
    assert r.returncode == 0 and "voclabs" in r.stdout
    assert "111122223333" not in r.stdout and "user1" not in r.stdout


def test_모든_infra_스크립트가_맨_위에서_가드를_source한다():
    """새 스크립트가 가드를 빠뜨리면 여기서 실패한다(CLAUDE.md 4절)."""
    scripts = [p for p in INFRA.glob("*.sh") if p.name != "common.sh"]
    assert scripts, "infra/에 검사할 스크립트가 없다"
    for p in scripts:
        body = [l.strip() for l in p.read_text(encoding="utf-8").splitlines()
                if l.strip() and not l.strip().startswith("#")]
        assert body, p.name
        assert re.fullmatch(r'source "\$\(dirname "\$\{BASH_SOURCE\[0\]\}"\)/common\.sh"(\s*#.*)?', body[0]), \
            f"{p.name}: 첫 명령이 common.sh source가 아님 → {body[0]!r}"
