#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Starshard "deploy to AWS in 5 minutes" — provision a t4g.small, install Docker,
# run the hub on the instance's loopback address. Only SSH (port 22) is opened.
# Requires `aws` CLI configured and a default VPC.
#
# Usage:
#   HUB_API_TOKEN=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')
#   export HUB_API_TOKEN
#   bash scripts/deploy-aws.sh
#
# Optional: SSH_CIDR=203.0.113.7/32 limits SSH in a new security group to that
# IPv4 range. Unset, SSH is open to any address (key required).
#
# Result: prints an SSH tunnel command and a ready-to-use MCP config snippet.
#
# This is a minimum-viable deployer. To serve the hub over the internet, use
# Cloudflare Tunnel per INSTALL.md instead of opening port 8080.

set -euo pipefail

REGION="${AWS_REGION:-ap-northeast-1}"
INSTANCE_TYPE="${INSTANCE_TYPE:-t4g.small}"
KEY_NAME="${KEY_NAME:-starshard-deploy}"
SG_NAME="${SG_NAME:-starshard-hub-sg}"
SSH_CIDR="${SSH_CIDR:-}"   # IPv4 range allowed to SSH; empty = any address
AMI_ID="${AMI_ID:-}"   # auto-resolve if empty (Ubuntu 24.04 arm64 in given region)

if [[ -z "${HUB_API_TOKEN:-}" ]]; then
  echo "ERROR: HUB_API_TOKEN must be set (see usage above)." >&2
  exit 1
fi

# Checked before any AWS call: a rejected range would leave behind a security
# group without an SSH rule, which the next run would reuse.
valid_ipv4_cidr() {
  local octet='(25[0-5]|2[0-4][0-9]|1[0-9][0-9]|[1-9]?[0-9])'
  local pattern="^${octet}(\.${octet}){3}/(3[0-2]|[12]?[0-9])\$"
  [[ "$1" =~ $pattern ]]
}
if [[ -n "$SSH_CIDR" ]] && ! valid_ipv4_cidr "$SSH_CIDR"; then
  echo "ERROR: SSH_CIDR must be an IPv4 range such as 203.0.113.7/32 (got: $SSH_CIDR)." >&2
  exit 1
fi

# Lists inbound rules of the reused group that let traffic reach port 8080.
# Reports only: other instances may use the group, so the owner decides.
SG_WARNING=""
check_reused_sg() {
  local rules rule_id proto from to cidr4 cidr6 group prefix src ports
  # shellcheck disable=SC2016  # backticks are JMESPath literals
  if ! rules=$(aws ec2 describe-security-group-rules --region "$REGION" \
    --filters "Name=group-id,Values=$SG_ID" \
    --query 'SecurityGroupRules[?IsEgress==`false` && (IpProtocol==`"-1"` || (IpProtocol==`"tcp"` && FromPort<=`8080` && ToPort>=`8080`))].[SecurityGroupRuleId,IpProtocol,FromPort,ToPort,CidrIpv4,CidrIpv6,ReferencedGroupInfo.GroupId,PrefixListId]' \
    --output text); then
    SG_WARNING="WARNING: could not read the rules of security group $SG_ID.
Check in the AWS console whether it still allows inbound port 8080."
    return
  fi
  while IFS=$'\t' read -r rule_id proto from to cidr4 cidr6 group prefix; do
    [[ "$rule_id" == sgr-* ]] || continue
    src="unknown source"
    for candidate in "$cidr4" "$cidr6" "$group" "$prefix"; do
      if [[ -n "$candidate" && "$candidate" != "None" ]]; then src="$candidate"; break; fi
    done
    ports="$proto $from-$to"
    if [[ "$proto" == "-1" ]]; then ports="all traffic"; fi
    SG_WARNING+="
  $rule_id ($ports from $src)"
    if [[ "$proto" == "-1" || "$from" != "$to" ]]; then
      SG_WARNING+="
    Also covers other ports. Make sure port 22 stays allowed before removing it."
    fi
    SG_WARNING+="
    aws ec2 revoke-security-group-ingress --region $REGION --group-id $SG_ID --security-group-rule-ids $rule_id"
  done <<< "$rules"
  if [[ -n "$SG_WARNING" ]]; then
    SG_WARNING="WARNING: security group $SG_ID already existed and still allows inbound port 8080.
This script did not change it. Any older hub using this group may be exposed
over plain HTTP. To remove a rule, run the command below it. Clients that
connect directly to port 8080 will lose access.
$SG_WARNING

An older hub also needs a new token: see INSTALL.md, \"Closing an older AWS deployment\"."
  fi
}

echo "=== [1/6] resolving Ubuntu 24.04 arm64 AMI in $REGION ==="
if [[ -z "$AMI_ID" ]]; then
  AMI_ID=$(aws ec2 describe-images --region "$REGION" \
    --owners 099720109477 \
    --filters 'Name=name,Values=ubuntu/images/hvm-ssd-gp3/ubuntu-noble-24.04-arm64-server-*' \
              'Name=state,Values=available' \
    --query 'Images | sort_by(@,& CreationDate)[-1].ImageId' --output text)
fi
echo "AMI: $AMI_ID"

echo "=== [2/6] ensuring key pair $KEY_NAME exists ==="
if ! aws ec2 describe-key-pairs --region "$REGION" --key-names "$KEY_NAME" >/dev/null 2>&1; then
  aws ec2 create-key-pair --region "$REGION" --key-name "$KEY_NAME" \
    --query 'KeyMaterial' --output text > "$HOME/.ssh/${KEY_NAME}.pem"
  chmod 600 "$HOME/.ssh/${KEY_NAME}.pem"
  echo "Created key at ~/.ssh/${KEY_NAME}.pem"
else
  echo "Key already exists."
fi

echo "=== [3/6] ensuring security group $SG_NAME ==="
SSH_WARNING=""
SG_ID=$(aws ec2 describe-security-groups --region "$REGION" \
  --filters "Name=group-name,Values=$SG_NAME" \
  --query 'SecurityGroups[0].GroupId' --output text 2>/dev/null || true)
if [[ "$SG_ID" == "None" || -z "$SG_ID" ]]; then
  SG_ID=$(aws ec2 create-security-group --region "$REGION" \
    --group-name "$SG_NAME" --description "Starshard hub" \
    --query 'GroupId' --output text)
  aws ec2 authorize-security-group-ingress --region "$REGION" --group-id "$SG_ID" \
    --protocol tcp --port 22 --cidr "${SSH_CIDR:-0.0.0.0/0}"
  echo "Created SG $SG_ID with port 22 open to ${SSH_CIDR:-any address}."
  # Below /8 is wider than the largest block given to one network, and catches a
  # dropped digit: /32, /24 and /16 become /3, /2 and /1.
  SSH_PREFIX="${SSH_CIDR##*/}"
  if [[ -z "$SSH_CIDR" || "$SSH_PREFIX" == "0" ]]; then
    echo "NOTE: anyone can reach SSH, though logging in needs your key. To limit it," >&2
    echo "change the group's port 22 rule. For a new group, set SSH_CIDR to your own" >&2
    echo "range beforehand." >&2
  elif (( SSH_PREFIX < 8 )); then
    echo "NOTE: SSH_CIDR=$SSH_CIDR lets $(( 1 << (32 - SSH_PREFIX) )) addresses reach SSH. Check the" >&2
    echo "number after the slash: /32 is a single address. To correct it, change the" >&2
    echo "group's port 22 rule." >&2
  fi
else
  echo "SG $SG_ID already exists."
  if [[ -n "$SSH_CIDR" ]]; then
    SSH_WARNING="WARNING: SSH_CIDR was not applied, so this run did not limit SSH to $SSH_CIDR.
It only affects a new security group, and $SG_ID keeps its current rules.
Change its port 22 rules yourself, or set SG_NAME to a new name before deploying."
    printf '\n%s\n\n' "$SSH_WARNING" >&2
  fi
  check_reused_sg
  if [[ -n "$SG_WARNING" ]]; then printf '\n%s\n\n' "$SG_WARNING" >&2; fi
fi

# Pass this as plain text: `aws ec2 run-instances` base64-encodes it.
echo "=== [4/6] rendering cloud-init user data ==="
USER_DATA=$(cat <<EOF
#cloud-config
package_update: true
packages: [docker.io, docker-compose-v2, git]
runcmd:
  - systemctl enable --now docker
  - usermod -aG docker ubuntu
  - cd /opt && git clone https://github.com/starshard-ai/reference-impl starshard
  - cd /opt/starshard && mkdir -p data
  - echo 'HUB_API_TOKEN=${HUB_API_TOKEN}' > /opt/starshard/.env
  - echo 'HUB_DB_PATH=/data/hub.sqlite' >> /opt/starshard/.env
  - cd /opt/starshard && docker compose --env-file .env up -d --build
EOF
)

echo "=== [5/6] launching instance ==="
INSTANCE_ID=$(aws ec2 run-instances --region "$REGION" \
  --image-id "$AMI_ID" --instance-type "$INSTANCE_TYPE" \
  --key-name "$KEY_NAME" --security-group-ids "$SG_ID" \
  --user-data "$USER_DATA" \
  --tag-specifications 'ResourceType=instance,Tags=[{Key=Name,Value=starshard-hub}]' \
  --query 'Instances[0].InstanceId' --output text)
echo "Instance: $INSTANCE_ID"

echo "=== [6/6] waiting for running + public IP ==="
aws ec2 wait instance-running --region "$REGION" --instance-ids "$INSTANCE_ID"
PUBLIC_IP=$(aws ec2 describe-instances --region "$REGION" --instance-ids "$INSTANCE_ID" \
  --query 'Reservations[0].Instances[0].PublicIpAddress' --output text)

cat <<MSG

================================================================
  Starshard hub deploying on instance $INSTANCE_ID ($PUBLIC_IP)

  The hub listens on the instance's localhost only. From your computer, open an
  SSH tunnel and keep it running while you use the hub:
    ssh -i ~/.ssh/${KEY_NAME}.pem -o ExitOnForwardFailure=yes -N -L 8080:127.0.0.1:8080 ubuntu@$PUBLIC_IP
  If port 8080 is taken on your computer, use -L 18080:127.0.0.1:8080 and
  localhost:18080 below.

  cloud-init takes a few minutes to install Docker + start the hub.
  Check readiness through the tunnel:
    curl -s http://localhost:8080/healthz
  Expect: {"ok":true,"version":"..."}

  SSH:
    ssh -i ~/.ssh/${KEY_NAME}.pem ubuntu@$PUBLIC_IP
  Logs:
    ssh ... "sudo journalctl -u cloud-final -f"

  MCP client snippet:
    {
      "mcpServers": {
        "starshard-hub": {
          "type": "http",
          "url": "http://localhost:8080/mcp",
          "headers": { "Authorization": "Bearer $HUB_API_TOKEN" }
        }
      }
    }

  To serve the hub over the internet, use Cloudflare Tunnel (see INSTALL.md).
  Do not open port 8080.
================================================================
MSG
# Repeated here because the lines above push the first copy out of view.
if [[ -n "$SSH_WARNING" ]]; then printf '\n%s\n' "$SSH_WARNING" >&2; fi
if [[ -n "$SG_WARNING" ]]; then printf '\n%s\n' "$SG_WARNING" >&2; fi
