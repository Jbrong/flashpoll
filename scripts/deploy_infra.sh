#!/usr/bin/env bash
# Build the API package and deploy the Terraform stack in infrastructure/.
# On the first run it also creates the state bucket (infrastructure/bootstrap) and
# writes infrastructure/backend.hcl. Always shows the plan and asks before applying.
#
# Usage: scripts/deploy_infra.sh [--skip-build] [--plan-only] [-- <extra terraform plan args>]
#   e.g. scripts/deploy_infra.sh -- -var table_deletion_protection=false
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
INFRA="$ROOT/infrastructure"
PLAN="$INFRA/tfplan"

SKIP_BUILD=false
PLAN_ONLY=false
while [[ $# -gt 0 ]]; do
  case "$1" in
    --skip-build) SKIP_BUILD=true ;;
    --plan-only) PLAN_ONLY=true ;;
    --) shift; break ;;
    -h|--help) sed -n '2,7p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done

# Prompts read from the terminal, so a non-interactive run aborts instead of hanging.
confirm() {
  local reply
  if ! { read -r -p "$1 [y/N] " reply </dev/tty; } 2>/dev/null; then
    echo "No terminal to confirm on." >&2
    return 1
  fi
  [[ "$reply" == "y" || "$reply" == "Y" ]]
}

# The plan file contains secrets (the origin secret); never leave it lying around.
trap 'rm -f "$PLAN"' EXIT

# 1. Prerequisites
for cmd in aws terraform; do
  command -v "$cmd" >/dev/null || { echo "Missing $cmd" >&2; exit 1; }
done
if "$SKIP_BUILD"; then
  [[ -f "$ROOT/backend/dist/lambda.zip" ]] || { echo "No backend/dist/lambda.zip; drop --skip-build." >&2; exit 1; }
else
  for cmd in pipenv zip; do
    command -v "$cmd" >/dev/null || { echo "Missing $cmd (needed to build the API)" >&2; exit 1; }
  done
fi

if [[ -z "${CLOUDFLARE_API_TOKEN:-}" ]]; then
  echo "CLOUDFLARE_API_TOKEN is not set (needed for the DNS records; see infrastructure/README.md)." >&2
  exit 1
fi

IDENTITY="$(aws sts get-caller-identity --query '[Account,Arn]' --output text)" || {
  echo "AWS credentials are not working. Sign in first (aws sso login / aws configure)." >&2
  exit 1
}
read -r ACCOUNT ARN <<<"$IDENTITY"
if [[ "$ARN" == *":root" ]]; then
  echo "Refusing to deploy as the root user. Use an IAM Identity Center or IAM identity." >&2
  exit 1
fi
echo "Deploying as $ARN (account $ACCOUNT)"

if [[ ! -f "$INFRA/terraform.tfvars" ]]; then
  echo "Note: infrastructure/terraform.tfvars not found; using defaults (no budget alert)."
elif ! grep -Eq '^[[:space:]]*budget_alert_email[[:space:]]*=' "$INFRA/terraform.tfvars"; then
  echo "Note: budget_alert_email is not set in terraform.tfvars; no spend alert will be created."
fi

# 2. State bucket + backend config (first run only)
if [[ ! -f "$INFRA/backend.hcl" ]]; then
  echo
  echo "No infrastructure/backend.hcl: the Terraform state bucket needs to be created first."
  terraform -chdir="$INFRA/bootstrap" init -input=false
  terraform -chdir="$INFRA/bootstrap" plan -input=false
  confirm "Create the state bucket in account $ACCOUNT?" || { echo "Aborted."; exit 1; }
  terraform -chdir="$INFRA/bootstrap" apply -input=false -auto-approve
  BUCKET="$(terraform -chdir="$INFRA/bootstrap" output -raw state_bucket)"
  # The bootstrap stack's aws_region defaults to us-east-1.
  printf 'bucket = "%s"\nregion = "us-east-1"\n' "$BUCKET" >"$INFRA/backend.hcl"
  echo "Wrote infrastructure/backend.hcl (bucket $BUCKET)"
fi

if ! grep -q "$ACCOUNT" "$INFRA/backend.hcl"; then
  echo "infrastructure/backend.hcl points at a state bucket outside account $ACCOUNT:" >&2
  cat "$INFRA/backend.hcl" >&2
  echo "Check your AWS profile, or fix backend.hcl." >&2
  exit 1
fi

# 3. API package
"$SKIP_BUILD" || "$ROOT/scripts/build_lambda.sh"

# 4. Plan, confirm, apply
terraform -chdir="$INFRA" init -input=false -backend-config=backend.hcl
terraform -chdir="$INFRA" plan -input=false -out "$PLAN" "$@"

if "$PLAN_ONLY"; then
  echo "Plan only; nothing applied."
  exit 0
fi
confirm "Apply this plan to account $ACCOUNT?" || { echo "Aborted; nothing applied."; exit 1; }
terraform -chdir="$INFRA" apply -input=false "$PLAN"

echo
terraform -chdir="$INFRA" output
echo
echo "Next: scripts/deploy_frontend.sh, then the smoke tests in infrastructure/README.md."
