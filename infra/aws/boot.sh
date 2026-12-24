#!/bin/bash
# Runs once, on the server's first start: installs Docker and what starts, updates and backs up the site.
# Terraform fills in the names. The site itself comes from the newest release (server.sh in it).
set -euxo pipefail

until curl -fsS -m 5 -o /dev/null https://checkip.amazonaws.com; do sleep 3; done   # its address is attached just after it starts

dd if=/dev/zero of=/swap bs=1M count=2048 status=none && chmod 600 /swap && mkswap /swap
echo '/swap none swap sw 0 0' >> /etc/fstab
swapon -a

dnf install -y docker
compose=/usr/local/lib/docker/cli-plugins/docker-compose
mkdir -p "$(dirname $compose)" /srv/tangent
curl -fsSL --retry 5 -o $compose https://github.com/docker/compose/releases/download/v5.8.1/docker-compose-linux-x86_64
echo "cf2713394ca63900da5d00e0be12045634cea93a504e1ab2f2ae24eed7f2d359  $compose" | sha256sum -c
chmod +x $compose

cat > /etc/tangent.env <<'ENV'
BUCKET=${bucket}
AWS_REGION=${region}
IMAGE_REPO=${image}
ENV

# Gets the newest release and lets its own script install it.
cat > /usr/local/bin/tangent-release <<'SH'
#!/bin/bash
set -euo pipefail
set -a; . /etc/tangent.env; set +a
cd /srv/tangent
aws s3 cp --only-show-errors "s3://$BUCKET/releases/site.tgz" next.tgz
tar xzOf next.tgz infra/aws/server.sh > /usr/local/bin/tangent-server.new
chmod +x /usr/local/bin/tangent-server.new
mv /usr/local/bin/tangent-server.new /usr/local/bin/tangent-server
exec tangent-server release
SH
chmod +x /usr/local/bin/tangent-release

unit() { cat > "/etc/systemd/system/$1"; }
unit tangent.service <<'UNIT'
[Unit]
Description=Newest release of Tangent
Wants=network-online.target
After=network-online.target docker.service
Requires=docker.service
[Service]
Type=oneshot
ExecStart=/usr/local/bin/tangent-release
[Install]
WantedBy=multi-user.target
UNIT
unit tangent-upload.service <<'UNIT'
[Service]
Type=oneshot
EnvironmentFile=/etc/tangent.env
ExecStart=/usr/local/bin/tangent-server upload
UNIT
unit tangent-upload.timer <<'UNIT'
[Timer]
OnCalendar=hourly
[Install]
WantedBy=timers.target
UNIT
unit tangent-night.service <<'UNIT'
[Service]
Type=oneshot
EnvironmentFile=/etc/tangent.env
ExecStart=/usr/local/bin/tangent-server night
UNIT
unit tangent-night.timer <<'UNIT'
[Timer]
OnCalendar=*-*-* 03:00:00 America/Toronto
[Install]
WantedBy=timers.target
UNIT

systemctl daemon-reload
systemctl enable --now docker tangent-upload.timer tangent-night.timer
systemctl enable tangent.service
systemctl start --no-block tangent.service   # until there is a release this fails, harmlessly
