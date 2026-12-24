#!/bin/bash
# Practises the whole life of the AWS server on a throwaway GitHub machine: setting up, deploying, a bad release,
# backing up, restoring, off and on. AWS is simulated (moto), and an Amazon Linux container is the server.
# Not covered: AWS's own permissions, the credit alerts, a real certificate and a real reboot.
set -euo pipefail
[ "${GITHUB_ACTIONS:-}" = true ] || { echo "Only for GitHub Actions: it replaces settings and takes ports 80 and 443."; exit 1; }
cd "$(dirname "$0")/../../.."
step() { echo; echo "=== $*"; }
die() { echo "FAIL  $*"; exit 1; }
expect() { [[ "$2" == *"$3"* ]] && echo "ok    $1" || die "$1: expected '$3' in: $2"; }

step "A simulated AWS, an image store and a server"
echo "127.0.0.1 moto 123456789012.moto" | sudo tee -a /etc/hosts >/dev/null
docker run -d --name moto -p 5000:5000 -e MOTO_IAM_LOAD_MANAGED_POLICIES=true motoserver/moto:5.2.7 >/dev/null
docker run -d --name registry -p 5005:5000 registry:2 >/dev/null
fake=$(mktemp -d) real=$(command -v aws)
printf '[default]\ns3 =\n  addressing_style = path\n' > "$fake/config"
export AWS_ENDPOINT_URL=http://moto:5000 AWS_ACCESS_KEY_ID=test AWS_SECRET_ACCESS_KEY=test AWS_REGION=us-east-2
export AWS_CONFIG_FILE="$fake/config" POLL_SECONDS=1 FAKE="$fake" REAL_AWS="$real"
docker run -d --name server --network host -v /var/run/docker.sock:/var/run/docker.sock -v /srv/tangent:/srv/tangent \
  -v "$fake/config:/root/.aws/config:ro" -e AWS_ENDPOINT_URL -e AWS_ACCESS_KEY_ID -e AWS_SECRET_ACCESS_KEY \
  amazonlinux:2023 sleep infinity >/dev/null
docker exec server dnf install -y -q awscli-2 tar gzip util-linux findutils >/dev/null   # a real server has these
on_server() { docker exec -i server bash -c "$1"; }
# No systemd in a container: note what it is asked to do.
on_server 'for c in systemctl swapon mkswap; do printf "#!/bin/bash\necho $c \$* >> /asked\n" > /usr/local/sbin/$c; chmod +x /usr/local/sbin/$c; done'

# What the simulator can't do: the account's plan, running commands on the server, and its power.
cat > "$fake/aws" <<'SH'
#!/bin/bash
case "$1 $2" in
"freetier get-account-plan-state") echo "${FAKE_PLAN:-FREE}" ;;
"ssm send-command")
  if [[ "$*" == *"--document-name tangent-deploy"* ]]; then run=/usr/local/bin/tangent-release
  else run=$(python3 -c 'import json,sys; a=sys.argv; print(json.loads(a[a.index("--parameters")+1])["commands"][0])' "$@"); fi
  docker exec server bash -c "$run" > "$FAKE/out" 2>&1 && echo Success > "$FAKE/status" || echo Failed > "$FAKE/status"
  echo command-1 ;;
"ssm get-command-invocation") if [[ "$*" == *"--query Status"* ]]; then cat "$FAKE/status"; else cat "$FAKE/out"; fi ;;
"ec2 stop-instances")
  "$REAL_AWS" "$@" && docker ps -q --filter label=com.docker.compose.project=tangent-server | xargs docker stop >/dev/null ;;
"ec2 start-instances")
  "$REAL_AWS" "$@" && { docker exec server /usr/local/bin/tangent-release > "$FAKE/boot" 2>&1 & } ;;
*) exec "$REAL_AWS" "$@" ;;
esac
SH
printf '#!/bin/bash\nexec %s -k "$@"\n' "$(command -v curl)" > "$fake/curl"   # localhost's certificate is home-made
chmod +x "$fake/aws" "$fake/curl"
export PATH="$fake:$PATH"
for _ in $(seq 30); do curl -s -o /dev/null http://moto:5000 && break; sleep 1; done

step "Setting up"
rm infra/aws/budget.tf   # the simulator has no alerts
cat > infra/aws/simulated_override.tf <<'TF'
terraform {
  backend "s3" {
    key                        = "terraform.tfstate"
    use_lockfile               = true
    use_path_style             = true
    skip_requesting_account_id = true
  }
}
provider "aws" {
  region            = var.region
  s3_use_path_style = true
}
TF
printf 'alert_email = "test@example.com"\nsite_address = "localhost"\n' > infra/aws/terraform.tfvars
printf 'SUPABASE_URL=https://example.supabase.co\nSUPABASE_PUBLISHABLE_KEY=made-up\n' > .env
expect "a paid account is refused" "$(FAKE_PLAN=PAID infra/aws/aws.sh apply 2>&1 || true)" "not the Free plan"
log=$(echo yes | infra/aws/aws.sh apply -no-color 2>&1) || { echo "$log" | tail -60; die "apply"; }
expect "everything is created" "$log" "Apply complete"
infra/aws/aws.sh settings
password() { aws ssm get-parameter --name /tangent/POSTGRES_PASSWORD --with-decryption --query Parameter.Value --output text; }
before=$(password)
[ ${#before} = 48 ] || die "the database password was not stored"
infra/aws/aws.sh settings >/dev/null
[ "$before" = "$(password)" ] || die "sending the settings again changed the database password"
echo "ok    settings are stored, and the password is kept"

export BUCKET=tangent-data-123456789012 IMAGE_REPO=localhost:5005/tangent SUPABASE_URL=https://example.supabase.co SUPABASE_PUBLISHABLE_KEY=made-up
# Its rule refuses connections without HTTPS, which is all the simulator has. Real AWS keeps the rule.
expect "storage refuses plain http" "$(aws s3api get-bucket-policy --bucket "$BUCKET" --query Policy --output text)" SecureTransport
aws s3api delete-bucket-policy --bucket "$BUCKET"
INSTANCE=$(terraform -chdir=infra/aws output -raw instance)
export INSTANCE

step "The server's first start"
sed -e "s|\${bucket}|$BUCKET|" -e "s|\${region}|$AWS_REGION|" -e "s|\${image}|$IMAGE_REPO|" infra/aws/boot.sh > "$fake/boot.sh"
on_server 'cat > /boot.sh && bash /boot.sh' < "$fake/boot.sh" > "$fake/boot.log" 2>&1 || { tail -30 "$fake/boot.log"; die "first start"; }
expect "it installs what it needs" "$(on_server 'docker compose version; cat /asked')" "start --no-block tangent.service"

running() { on_server 'cat /srv/tangent/RELEASE'; }
healthy() { expect "the site answers" "$(curl -s https://localhost/health)" UP; }
sql() { on_server "cd /srv/tangent && docker compose -f docker-compose.server.yml --env-file .env.server exec -T postgres psql -qAt -U tangent -d tangent -c \"$1\""; }

step "First deploy"
IMAGE_TAG=one infra/aws/deploy.sh || { cat "$fake/out" || true; die "first deploy"; }
expect "release" "$(running)" one
on_server 'cd /srv/tangent && infra/server/smoke.sh'
sql "CREATE TABLE rehearsal AS SELECT 'kept' AS word"

step "Off, a deploy while it is off, and on"
infra/aws/aws.sh off
backup=$(aws s3api list-objects-v2 --bucket "$BUCKET" --prefix backups/tangent- --query 'Contents[-1].Key' --output text)
expect "the backup is in S3" "$backup" .dump
expect "deploying waits" "$(IMAGE_TAG=two infra/aws/deploy.sh 2>&1)" "The server is stopped"
expect "still the old release" "$(running)" one
infra/aws/aws.sh on || { cat "$fake/boot"; die "switching on"; }
for _ in $(seq 60); do grep -q 'Running release' "$fake/boot" && break; sleep 2; done
expect "it installed the waiting release" "$(cat "$fake/boot")" "Running release two"
healthy
infra/aws/aws.sh status

step "A release that doesn't start"
cp docker-compose.server.yml "$fake/good.yml"
python3 - <<'PY'
p = 'docker-compose.server.yml'
s = open(p).read()
line = '    image: ${IMAGE_REPO:-tangent-server}:api-${IMAGE_TAG:-local}\n'
assert line in s
s = s.replace(line, line + '    entrypoint: ["false"]\n')
a = s.index('  api:\n')
s = s[:a] + s[a:].replace('    <<: *defaults\n', '    <<: *defaults\n    restart: "no"\n', 1)
open(p, 'w').write(s)
PY
if IMAGE_TAG=three infra/aws/deploy.sh; then die "a broken release counted as deployed"; fi
expect "it went back" "$(cat "$fake/out")" "Went back to two"
expect "release" "$(running)" two
healthy
cp "$fake/good.yml" docker-compose.server.yml

step "Restoring a backup"
sql "DROP TABLE rehearsal"
infra/aws/aws.sh restore "$backup"
expect "the data is back" "$(sql 'SELECT word FROM rehearsal')" kept
healthy
infra/aws/aws.sh backup-download
[ -s "backups/aws/$(basename "$backup")" ] || ls backups/aws/*.dump >/dev/null || die "no copy outside AWS"

step "The night"
on_server 'set -a; . /etc/tangent.env; tangent-server night'
expect "it switches itself off" "$(on_server 'tail -1 /asked')" "systemctl poweroff"
echo; echo "The whole rehearsal passed"
