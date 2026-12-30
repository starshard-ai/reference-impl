# SPDX-License-Identifier: Apache-2.0
"""Runs scripts/deploy-aws.sh against a fake `aws`. No AWS account is involved."""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "scripts" / "deploy-aws.sh"

FAKE_AWS = f"""#!{sys.executable}
import json, os, sys
args = sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(json.dumps(args) + "\\n")
command = args[1]
if command == "describe-security-group-rules" and os.environ["FAKE_RULES"] == "error":
    sys.exit("AccessDenied")
print({{
    "describe-images": "ami-1",
    "describe-security-groups": os.environ["FAKE_SG"],
    "create-security-group": "sg-new",
    "describe-security-group-rules": os.environ["FAKE_RULES"],
    "run-instances": "i-1",
    "describe-instances": "203.0.113.7",
}}.get(command, ""))
"""


@pytest.fixture
def deploy(tmp_path):
    fake = tmp_path / "bin" / "aws"
    fake.parent.mkdir()
    fake.write_text(FAKE_AWS)
    fake.chmod(0o755)
    log = tmp_path / "calls.jsonl"

    def run(sg="None", rules=""):
        result = subprocess.run(
            ["bash", str(SCRIPT)],
            env={
                "PATH": f"{fake.parent}{os.pathsep}{os.environ['PATH']}",
                "HOME": str(tmp_path),
                "HUB_API_TOKEN": "test-token",
                "FAKE_LOG": str(log),
                "FAKE_SG": sg,
                "FAKE_RULES": rules,
            },
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        assert result.returncode == 0, result.stderr
        calls = [json.loads(line) for line in log.read_text().splitlines()]
        assert not any(c[1].startswith("revoke") for c in calls)
        return result, calls

    return run


def _ingress_calls(calls):
    return [c for c in calls if c[1] == "authorize-security-group-ingress"]


def test_new_deploy_is_loopback_only(deploy):
    result, calls = deploy()
    ingress = _ingress_calls(calls)
    assert [c[c.index("--port") + 1] for c in ingress] == ["22"]

    run_call = next(c for c in calls if c[1] == "run-instances")
    user_data = base64.b64decode(run_call[run_call.index("--user-data") + 1]).decode()
    assert "HUB_API_TOKEN=test-token" in user_data
    assert "HUB_PUBLISH_HOST" not in user_data

    assert "-L 8080:127.0.0.1:8080 ubuntu@203.0.113.7" in result.stdout
    assert "http://203.0.113.7" not in result.stdout
    assert "WARNING" not in result.stderr


def test_reused_group_with_open_port_warns_without_changing_it(deploy):
    rules = (
        "sgr-a\ttcp\t8080\t8080\t0.0.0.0/0\tNone\tNone\tNone\n"
        "sgr-b\t-1\t-1\t-1\tNone\t::/0\tNone\tNone"
    )
    result, calls = deploy(sg="sg-old", rules=rules)
    assert _ingress_calls(calls) == []
    assert "sgr-a (tcp 8080-8080 from 0.0.0.0/0)" in result.stderr
    assert "sgr-b (all traffic from ::/0)" in result.stderr
    assert result.stderr.count("Also covers other ports") == 2  # sgr-b, shown twice
    for rule in ("sgr-a", "sgr-b"):
        assert (
            "aws ec2 revoke-security-group-ingress --region ap-northeast-1 "
            f"--group-id sg-old --security-group-rule-ids {rule}\n"
        ) in result.stderr


def test_reused_group_without_open_port_is_quiet(deploy):
    result, _ = deploy(sg="sg-old")
    assert "WARNING" not in result.stderr


def test_unreadable_group_rules_warn(deploy):
    result, _ = deploy(sg="sg-old", rules="error")
    assert "could not read the rules of security group sg-old" in result.stderr
