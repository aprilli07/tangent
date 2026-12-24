#!/bin/bash
# The AWS side of Tangent, from your laptop (`make aws-...`). Needs the AWS CLI, signed in with `aws login`,
# and Terraform. It refuses to create anything unless the account is on the Free plan.
set -euo pipefail
cd "$(dirname "$0")/../.."
export AWS_REGION=${AWS_REGION:-us-east-2} AWS_PAGER=
say() { echo "$@" >&2; }
fail() { say "$@"; exit 1; }

account() {
  [ -n "${id:-}" ] || id=$(aws sts get-caller-identity --query Account --output text) || fail "Sign in first: aws login"
  export TF_VAR_region=$AWS_REGION
}

plan_state() { aws freetier get-account-plan-state --region us-east-1 --output text --query "$1"; }

free_plan_only() {
  local plan
  plan=$(plan_state accountPlanType) || fail "Couldn't read the account's plan, so nothing was changed."
  [ "$plan" = FREE ] || fail "This account is on the $plan plan, not the Free plan, so nothing was changed."
}

prepare() {   # the sign-in of `aws login` for Terraform, and its state in a private bucket
  account
  local bucket="tangent-state-$id" region=() keys
  if ! aws s3api head-bucket --bucket "$bucket" >/dev/null 2>&1; then
    free_plan_only
    say "Making $bucket, where Terraform remembers what it created"
    [ "$AWS_REGION" = us-east-1 ] || region=(--create-bucket-configuration "LocationConstraint=$AWS_REGION")
    aws s3api create-bucket --bucket "$bucket" ${region[@]+"${region[@]}"} >/dev/null   # new buckets are private and encrypted
    aws s3api put-bucket-versioning --bucket "$bucket" --versioning-configuration Status=Enabled
  fi
  keys=$(aws configure export-credentials --format env)
  eval "$keys"
  tf init -input=false -reconfigure -backend-config="bucket=$bucket" -backend-config="region=$AWS_REGION" >/dev/null
}

tf() { terraform -chdir=infra/aws "$@"; }

inputs() {
  local file=infra/aws/terraform.tfvars email
  [ -e "$file" ] && return
  read -r -p "Email for warnings about used credits (kept in $file, which git ignores): " email
  printf 'alert_email = "%s"\n' "$email" > "$file"
}

server() { tf output -raw instance; }
state() { aws ec2 describe-instances --instance-ids "$1" --query 'Reservations[0].Instances[0].State.Name' --output text; }

remote() {   # remote <instance> <command>: run it on the server and show what it says
  local cmd status
  cmd=$(aws ssm send-command --instance-ids "$1" --document-name AWS-RunShellScript --query Command.CommandId --output text \
    --parameters "{\"commands\":[\"set -a; . /etc/tangent.env; $2\"],\"executionTimeout\":[\"3600\"]}")
  while true; do
    sleep "${POLL_SECONDS:-5}"
    status=$(aws ssm get-command-invocation --command-id "$cmd" --instance-id "$1" --query Status --output text 2>/dev/null || echo Pending)
    case $status in Pending | InProgress | Delayed) ;; *) break ;; esac
  done
  aws ssm get-command-invocation --command-id "$cmd" --instance-id "$1" --query '[StandardOutputContent,StandardErrorContent]' --output text
  [ "$status" = Success ]
}

put() {   # put <name> <value>: as a secret, through a private file, so it isn't on a command line others can see
  local file status=0   # a file, not a pipe: the AWS CLI reads it twice
  file=$(umask 077; mktemp "${TMPDIR:-/tmp}/tangent.XXXXXX")
  printf '%s' "$2" | python3 -c 'import json,sys; print(json.dumps({"Name": "/tangent/" + sys.argv[1], "Value": sys.stdin.read(), "Type": "SecureString", "Overwrite": True}))' "$1" > "$file"
  aws ssm put-parameter --cli-input-json "file://$file" >/dev/null || status=$?
  rm -f "$file"
  [ "$status" = 0 ] || fail "Couldn't store $1"
  echo "Stored $1"
}

case "${1:-}" in
plan | apply | github | on | off | status | logs | shell | copy-data | restore | backup-download | destroy) prepare ;;
esac

case "${1:-}" in
plan) inputs; tf plan ;;
apply) inputs; free_plan_only; tf apply "${@:2}" ;;   # shows the plan and asks

settings)   # the server's secrets, from .env
  account; free_plan_only
  if ! aws ssm get-parameter --name /tangent/POSTGRES_PASSWORD >/dev/null 2>&1; then
    put POSTGRES_PASSWORD "$(openssl rand -hex 24)"
  fi
  for name in SUPABASE_URL SUPABASE_PUBLISHABLE_KEY OPENROUTER_API_KEY YOUTUBE_API_KEY; do
    value=$(sed -n "s/^$name=//p" .env | head -1 | tr -d "\"'\r")
    if [ -n "$value" ]; then put "$name" "$value"; else echo "$name is not in .env, skipped"; fi
  done ;;

github)   # lets GitHub deploy after a merge. None of these are secret.
  gh variable set AWS_REGION --body "$AWS_REGION"
  gh variable set AWS_BUCKET --body "$(tf output -raw bucket)"
  gh variable set AWS_IMAGE_REPO --body "$(tf output -raw image)"
  gh variable set AWS_INSTANCE --body "$(tf output -raw instance)"
  for name in SUPABASE_URL SUPABASE_PUBLISHABLE_KEY; do   # both end up in the web app
    gh variable set "$name" --body "$(sed -n "s/^$name=//p" .env | head -1 | tr -d "\"'\r")"
  done
  gh variable set AWS_DEPLOY_ROLE --body "$(tf output -raw deploy_role)" ;;   # last: this one switches deploying on

on)
  free_plan_only
  i=$(server) site=$(tf output -raw site)
  aws ec2 start-instances --instance-ids "$i" >/dev/null
  echo "Starting; this takes a few minutes"
  for _ in $(seq 60); do
    [[ $(curl -fs -m 5 "$site/health") != *UP* ]] || { echo "On: $site"; exit 0; }
    sleep "${POLL_SECONDS:-10}"
  done
  fail "It is on, but the site doesn't answer yet: make aws-logs" ;;

off)
  i=$(server)
  [ "$(state "$i")" = running ] || fail "It is $(state "$i") already."
  remote "$i" "tangent-server backup" || say "No new backup; the data stays on the server's disk."
  aws ec2 stop-instances --instance-ids "$i" >/dev/null
  echo "Off. Its disk and address still use about \$6 of credits a month." ;;

status)
  echo "Plan: $(plan_state accountPlanType), until $(plan_state accountPlanExpirationDate)"
  echo "Credits left: $(plan_state 'accountPlanRemainingCredits.[amount,unit]')"
  i=$(server)
  echo "Server: $(state "$i"), $(tf output -raw site)"
  echo "Newest backup in S3: $(aws s3 ls "s3://$(tf output -raw bucket)/backups/" | tail -1)" ;;

logs) remote "$(server)" "journalctl -u tangent -n 40 --no-pager; cd /srv/tangent; docker compose -f docker-compose.server.yml --env-file .env.server ps; docker compose -f docker-compose.server.yml --env-file .env.server logs --tail 40 api" ;;

shell) aws ssm start-session --target "$(server)" ;;

copy-data)   # the laptop's development database replaces the server's
  i=$(server) bucket=$(tf output -raw bucket)
  [ "$(state "$i")" = running ] || fail "Switch it on first: make aws-on"
  mkdir -p backups
  file=$(mktemp backups/laptop.XXXXXX)
  trap 'rm -f "$file"' EXIT
  docker compose exec -T postgres pg_dump -U tangent -Fc -Z zstd:3 --no-owner tangent > "$file"
  echo "Sending $(du -h "$file" | cut -f1)"
  aws s3 cp --only-show-errors "$file" "s3://$bucket/incoming/laptop.dump"
  remote "$i" "tangent-server restore incoming/laptop.dump"
  aws s3 rm --only-show-errors "s3://$bucket/incoming/laptop.dump" ;;

restore)   # restore backups/...: one of the backups in S3 replaces the server's database
  key=${2:-}
  [[ "$key" =~ ^backups/tangent-[0-9-]+\.dump$ ]] || { aws s3 ls "s3://$(tf output -raw bucket)/backups/"; fail "Which one? FILE=backups/..."; }
  i=$(server)
  [ "$(state "$i")" = running ] || fail "Switch it on first: make aws-on"
  remote "$i" "tangent-server restore $key" ;;

backup-download)   # a copy outside AWS: only the newest is kept
  bucket=$(tf output -raw bucket)
  newest=$(aws s3api list-objects-v2 --bucket "$bucket" --prefix backups/tangent- --query 'sort_by(Contents || `[]`, &Key)[-1].Key' --output text)
  [ "$newest" != None ] || fail "There is no backup in S3."
  mkdir -p backups/aws
  aws s3 cp --only-show-errors "s3://$bucket/$newest" "backups/aws/$(basename "$newest")"
  find backups/aws -name 'tangent-[0-9]*.dump' ! -name "$(basename "$newest")" -delete
  echo "Saved backups/aws/$(basename "$newest")" ;;

destroy)   # Terraform lists everything and asks, twice
  inputs
  say "This deletes the server, its database and every backup in AWS. Run make aws-backup-download first to keep a copy."
  tf apply -var protect=false
  tf destroy -var protect=false
  echo "Secrets stay in Parameter Store under /tangent and cost nothing." ;;

*) fail "use: aws.sh plan|apply|settings|github|on|off|status|logs|shell|copy-data|restore|backup-download|destroy" ;;
esac
