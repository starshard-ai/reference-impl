#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Starshard "deploy to AWS in 5 minutes" — provision a t4g.small, install Docker,
# run the hub, open ports. Requires `aws` CLI configured and a default VPC.
#
# Usage:
#   HUB_API_TOKEN=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')
#   export HUB_API_TOKEN
#   bash scripts/deploy-aws.sh
#
# Result: prints the public IP and a ready-to-use MCP config snippet.
#
# This is a minimum-viable deployer. For production use Cloudflare Tunnel per
# INSTALL.md so you don't expose a public port.

set -euo pipefail

REGION="${AWS_REGION:-ap-northeast-1}"
INSTANCE_TYPE="${INSTANCE_TYPE:-t4g.small}"
KEY_NAME="${KEY_NAME:-starshard-deploy}"
SG_NAME="${SG_NAME:-starshard-hub-sg}"
AMI_ID="${AMI_ID:-}"   # auto-resolve if empty (Ubuntu 24.04 arm64 in given region)

if [[ -z "${HUB_API_TOKEN:-}" ]]; then
  echo "ERROR: HUB_API_TOKEN must be set (see usage above)." >&2
  exit 1
fi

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
SG_ID=$(aws ec2 describe-security-groups --region "$REGION" \
  --filters "Name=group-name,Values=$SG_NAME" \
  --query 'SecurityGroups[0].GroupId' --output text 2>/dev/null || true)
if [[ "$SG_ID" == "None" || -z "$SG_ID" ]]; then
  SG_ID=$(aws ec2 create-security-group --region "$REGION" \
    --group-name "$SG_NAME" --description "Starshard hub" \
    --query 'GroupId' --output text)
  aws ec2 authorize-security-group-ingress --region "$REGION" --group-id "$SG_ID" \
    --protocol tcp --port 22 --cidr 0.0.0.0/0
  aws ec2 authorize-security-group-ingress --region "$REGION" --group-id "$SG_ID" \
    --protocol tcp --port 8080 --cidr 0.0.0.0/0
  echo "Created SG $SG_ID with 22 + 8080 open."
else
  echo "SG $SG_ID already exists."
fi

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
  - echo 'HUB_PUBLISH_HOST=0.0.0.0' >> /opt/starshard/.env
  - cd /opt/starshard && docker compose --env-file .env up -d --build
EOF
)
USER_DATA_B64=$(printf '%s' "$USER_DATA" | base64 | tr -d '\n')

echo "=== [5/6] launching instance ==="
INSTANCE_ID=$(aws ec2 run-instances --region "$REGION" \
  --image-id "$AMI_ID" --instance-type "$INSTANCE_TYPE" \
  --key-name "$KEY_NAME" --security-group-ids "$SG_ID" \
  --user-data "$USER_DATA_B64" \
  --tag-specifications 'ResourceType=instance,Tags=[{Key=Name,Value=starshard-hub}]' \
  --query 'Instances[0].InstanceId' --output text)
echo "Instance: $INSTANCE_ID"

echo "=== [6/6] waiting for running + public IP ==="
aws ec2 wait instance-running --region "$REGION" --instance-ids "$INSTANCE_ID"
PUBLIC_IP=$(aws ec2 describe-instances --region "$REGION" --instance-ids "$INSTANCE_ID" \
  --query 'Reservations[0].Instances[0].PublicIpAddress' --output text)

cat <<MSG

================================================================
  Starshard hub deploying on: http://$PUBLIC_IP:8080

  cloud-init takes ~2 minutes to install Docker + start the hub.
  Check readiness:
    curl -s http://$PUBLIC_IP:8080/healthz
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
          "url": "http://$PUBLIC_IP:8080/mcp",
          "headers": { "Authorization": "Bearer $HUB_API_TOKEN" }
        }
      }
    }

  For production, front this with Cloudflare Tunnel (see INSTALL.md) so the
  hub is not on a public port.
================================================================
MSG
