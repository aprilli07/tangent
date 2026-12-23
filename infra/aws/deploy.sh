#!/bin/bash
# Run by GitHub after a merge, once all checks pass: builds the images, stores the release and has the server
# install it. If the server is off, it installs the release when it is next switched on.
set -euo pipefail
cd "$(dirname "$0")/../.."
: "${BUCKET:?}" "${IMAGE_REPO:?}" "${INSTANCE:?}" "${IMAGE_TAG:?}"
export IMAGE_REPO IMAGE_TAG POSTGRES_PASSWORD=unused   # the last only so the file can be read

aws ecr get-login-password | docker login --username AWS --password-stdin "${IMAGE_REPO%%/*}"
for pair in web:web api:api ml:ml youtube-refresh:ingest; do
  tag="${pair#*:}-$IMAGE_TAG"
  if aws ecr describe-images --repository-name "${IMAGE_REPO##*/}" --image-ids imageTag="$tag" >/dev/null 2>&1; then
    echo "$tag is already there"   # this job was run again
  else
    docker compose -f docker-compose.server.yml build --quiet "${pair%:*}"
    docker push --quiet "$IMAGE_REPO:$tag"
  fi
done

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
echo "$IMAGE_TAG" > "$work/RELEASE"
tar czf "$work/site.tgz" docker-compose.server.yml infra/server infra/postgres infra/aws/server.sh -C "$work" RELEASE
aws s3 cp --only-show-errors "$work/site.tgz" "s3://$BUCKET/releases/site.tgz"
echo "Stored release $IMAGE_TAG"

state=$(aws ec2 describe-instances --instance-ids "$INSTANCE" --query 'Reservations[0].Instances[0].State.Name' --output text)
if [ "$state" != running ]; then
  echo "The server is $state. It installs this release when it is switched on (make aws-on)."
  exit 0
fi
id=$(aws ssm send-command --instance-ids "$INSTANCE" --document-name tangent-deploy --query Command.CommandId --output text)
for _ in $(seq 160); do
  sleep "${POLL_SECONDS:-10}"
  status=$(aws ssm get-command-invocation --command-id "$id" --instance-id "$INSTANCE" --query Status --output text 2>/dev/null || echo Pending)
  case $status in
  Pending | InProgress | Delayed) ;;
  Success) echo "The server runs release $IMAGE_TAG"; exit 0 ;;
  *) echo "Installing it: $status. The server went back to the release before, if there was one. See make aws-logs."; exit 1 ;;
  esac
done
echo "No answer from the server"; exit 1
