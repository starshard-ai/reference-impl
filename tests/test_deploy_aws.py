# SPDX-License-Identifier: Apache-2.0
"""Runs scripts/deploy-aws.sh against a fake `aws`. No AWS account is involved.

The fake returns canned text, except for security group rules: there it evaluates
the script's own --query with jmespath, the library the real CLI uses.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "scripts" / "deploy-aws.sh"

FAKE_AWS = f"""#!{sys.executable}
import json, os, sys
import jmespath
args = sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(json.dumps(args) + "\\n")
command = args[1]
if command == "describe-security-group-rules" and os.environ["FAKE_RULES"] == "error":
    sys.exit("AccessDenied")
if command == "describe-security-group-rules":
    rules = json.loads(os.environ["FAKE_RULES"])
    query = args[args.index("--query") + 1]
    for row in jmespath.search(query, {{"SecurityGroupRules": rules}}):
        print(*("None" if value is None else value for value in row), sep="\\t")
    sys.exit()
print({{
    "describe-images": "ami-1",
    "describe-security-groups": os.environ["FAKE_SG"],
    "create-security-group": "sg-new",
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

    def run(sg="None", rules="[]", expect=0, stderr=subprocess.PIPE, **env):
        result = subprocess.run(
            ["bash", str(SCRIPT)],
            env={
                "PATH": f"{fake.parent}{os.pathsep}{os.environ['PATH']}",
                "HOME": str(tmp_path),
                "HUB_API_TOKEN": "test-token",
                "FAKE_LOG": str(log),
                "FAKE_SG": sg,
                "FAKE_RULES": rules,
                **env,
            },
            stdout=subprocess.PIPE,
            stderr=stderr,
            text=True,
            timeout=30,
            check=False,
        )
        assert result.returncode == expect, result.stderr
        lines = log.read_text().splitlines() if log.exists() else []
        calls = [json.loads(line) for line in lines]
        assert not any(c[1].startswith("revoke") for c in calls)
        return result, calls

    return run


def _rule(rule_id, protocol, first, last, *, egress=False, **source):
    return {
        "SecurityGroupRuleId": rule_id,
        "IsEgress": egress,
        "IpProtocol": protocol,
        "FromPort": first,
        "ToPort": last,
        **source,
    }


def _ingress_calls(calls):
    return [c for c in calls if c[1] == "authorize-security-group-ingress"]


def test_new_deploy_is_loopback_only(deploy):
    result, calls = deploy()
    ingress = _ingress_calls(calls)
    assert [c[c.index("--port") + 1] for c in ingress] == ["22"]

    run_call = next(c for c in calls if c[1] == "run-instances")
    # Plain text: the real CLI does the base64 encoding.
    user_data = run_call[run_call.index("--user-data") + 1]
    assert user_data.startswith("#cloud-config\n")
    assert "HUB_API_TOKEN=test-token" in user_data
    assert "HUB_PUBLISH_HOST" not in user_data

    assert "-L 8080:127.0.0.1:8080 ubuntu@203.0.113.7" in result.stdout
    assert "http://203.0.113.7" not in result.stdout
    assert "WARNING" not in result.stderr


def test_reused_group_with_open_port_warns_without_changing_it(deploy):
    rules = [
        _rule("sgr-a", "tcp", 8080, 8080, CidrIpv4="0.0.0.0/0"),
        _rule("sgr-b", "-1", -1, -1, CidrIpv6="::/0"),
        _rule("sgr-c", "tcp", 0, 65535, ReferencedGroupInfo={"GroupId": "sg-x"}),
    ]
    result, calls = deploy(sg="sg-old", rules=json.dumps(rules))
    assert _ingress_calls(calls) == []
    assert "sgr-a (tcp 8080-8080 from 0.0.0.0/0)" in result.stderr
    assert "sgr-b (all traffic from ::/0)" in result.stderr
    assert result.stderr.count("Also covers other ports") == 4  # b and c, shown twice
    assert "sgr-c (tcp 0-65535 from sg-x)" in result.stderr
    for rule in ("sgr-a", "sgr-b", "sgr-c"):
        assert (
            "aws ec2 revoke-security-group-ingress --region ap-northeast-1 "
            f"--group-id sg-old --security-group-rule-ids {rule}\n"
        ) in result.stderr


def test_reused_group_without_open_port_is_quiet(deploy):
    rules = [
        _rule("sgr-ssh", "tcp", 22, 22, CidrIpv4="0.0.0.0/0"),
        _rule("sgr-below", "tcp", 1, 8079, CidrIpv4="0.0.0.0/0"),
        _rule("sgr-above", "tcp", 8081, 9000, CidrIpv4="0.0.0.0/0"),
        _rule("sgr-udp", "udp", 8080, 8080, CidrIpv4="0.0.0.0/0"),
        _rule("sgr-out", "-1", -1, -1, egress=True, CidrIpv4="0.0.0.0/0"),
    ]
    result, _ = deploy(sg="sg-old", rules=json.dumps(rules))
    assert "WARNING" not in result.stderr


def test_unreadable_group_rules_warn(deploy):
    result, _ = deploy(sg="sg-old", rules="error")
    assert "could not read the rules of security group sg-old" in result.stderr


def _ssh_cidrs(calls):
    return [c[c.index("--cidr") + 1] for c in _ingress_calls(calls)]


def test_ssh_is_open_with_a_note_by_default(deploy):
    result, calls = deploy()
    assert _ssh_cidrs(calls) == ["0.0.0.0/0"]
    assert "NOTE: anyone can reach SSH" in result.stderr


@pytest.mark.parametrize("cidr", ["203.0.113.0/24", "10.0.0.0/8", "203.0.113.7/32"])
def test_ssh_cidr_limits_a_new_group(deploy, cidr):
    result, calls = deploy(SSH_CIDR=cidr)
    assert _ssh_cidrs(calls) == [cidr]
    assert result.stderr == ""


@pytest.mark.parametrize("cidr", ["0.0.0.0/0", "203.0.113.7/0"])
def test_ssh_cidr_open_to_everyone_gets_the_same_note(deploy, cidr):
    result, calls = deploy(SSH_CIDR=cidr)
    assert _ssh_cidrs(calls) == [cidr]
    assert "NOTE: anyone can reach SSH" in result.stderr


@pytest.mark.parametrize(
    ("cidr", "addresses"),
    [("203.0.113.7/1", 2**31), ("203.0.113.7/3", 2**29), ("10.0.0.0/7", 2**25)],
)
def test_very_wide_ssh_cidr_is_applied_with_a_note(deploy, cidr, addresses):
    result, calls = deploy(SSH_CIDR=cidr)
    assert _ssh_cidrs(calls) == [cidr]
    assert f"NOTE: SSH_CIDR={cidr} lets {addresses} addresses reach SSH" in result.stderr
    assert "anyone can reach SSH" not in result.stderr


def test_ssh_cidr_is_not_applied_to_a_reused_group(deploy):
    result, calls = deploy(sg="sg-old", SSH_CIDR="203.0.113.7/32")
    assert _ingress_calls(calls) == []
    # Shown when the group is found and again after the closing instructions.
    assert result.stderr.count("SSH_CIDR was not applied") == 2


def test_both_reused_group_warnings_are_repeated_at_the_end(deploy):
    rules = [_rule("sgr-a", "tcp", 8080, 8080, CidrIpv4="0.0.0.0/0")]
    result, _ = deploy(
        sg="sg-old",
        rules=json.dumps(rules),
        SSH_CIDR="203.0.113.7/32",
        stderr=subprocess.STDOUT,  # one stream, so the order is visible
    )
    ending = result.stdout.split("Do not open port 8080.")[1]
    assert "SSH_CIDR was not applied" in ending
    assert "still allows inbound port 8080" in ending


@pytest.mark.parametrize(
    "cidr", ["203.0.113.7", "256.0.0.1/32", "10.0.0.0/33", "2001:db8::/32", "1.2.3.4/32 x"]
)
def test_bad_ssh_cidr_stops_before_any_aws_call(deploy, cidr):
    result, calls = deploy(expect=1, SSH_CIDR=cidr)
    assert calls == []
    assert "SSH_CIDR must be an IPv4 range" in result.stderr
