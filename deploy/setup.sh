#!/bin/sh
# Installs the jobwatch gateway on a fresh Ubuntu VM (Oracle Always Free). Run as root from the repo folder:
#   sudo DOMAIN=jobserver.duckdns.org sh deploy/setup.sh
# It installs Python deps and Caddy (automatic HTTPS), opens ports 80/443, and starts the gateway as a service.
# The secrets go into /etc/jobwatch.env (edit it, then: systemctl restart jobwatch).
set -e
: "${DOMAIN:?set DOMAIN, e.g. DOMAIN=jobserver.duckdns.org}"
APP=/opt/jobwatch

apt-get update -y
apt-get install -y python3 python3-venv python3-pip debian-keyring debian-archive-keyring apt-transport-https curl gpg
if ! command -v caddy >/dev/null; then
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' > /etc/apt/sources.list.d/caddy-stable.list
  apt-get update -y && apt-get install -y caddy
fi

[ "$(pwd)" = "$APP" ] || { mkdir -p "$APP"; cp -a . "$APP"/; }
cd "$APP"
python3 -m venv venv
venv/bin/pip install -q -r requirements.txt

mkdir -p /var/lib/jobwatch
if [ ! -f /etc/jobwatch.env ]; then
  cat > /etc/jobwatch.env <<EOF
JOBWATCH_BASE_URL=https://$DOMAIN
JOBWATCH_GW_DATA=/var/lib/jobwatch
JOBWATCH_SMTP_HOST=smtp.gmail.com
JOBWATCH_SMTP_USER=
JOBWATCH_SMTP_PASSWORD=
JOBWATCH_MAX_USERS=10
GOOGLE_CLIENT_ID=
GOOGLE_CLIENT_SECRET=
FACEBOOK_APP_ID=
FACEBOOK_APP_SECRET=
EOF
  chmod 600 /etc/jobwatch.env
fi

cat > /etc/systemd/system/jobwatch.service <<EOF
[Unit]
Description=jobwatch gateway
After=network-online.target

[Service]
WorkingDirectory=$APP
ExecStart=$APP/venv/bin/python gateway.py
EnvironmentFile=/etc/jobwatch.env
Restart=always

[Install]
WantedBy=multi-user.target
EOF

cat > /etc/caddy/Caddyfile <<EOF
$DOMAIN {
    reverse_proxy 127.0.0.1:8080
}
EOF

# Oracle's Ubuntu image blocks everything but SSH in iptables
iptables -C INPUT -p tcp --dport 80 -j ACCEPT 2>/dev/null || iptables -I INPUT 5 -p tcp --dport 80 -j ACCEPT
iptables -C INPUT -p tcp --dport 443 -j ACCEPT 2>/dev/null || iptables -I INPUT 5 -p tcp --dport 443 -j ACCEPT
command -v netfilter-persistent >/dev/null && netfilter-persistent save || true

systemctl daemon-reload
systemctl enable --now jobwatch
systemctl restart caddy
echo "Done. Fill in /etc/jobwatch.env (SMTP user/password), then: systemctl restart jobwatch"
echo "Check: curl -s https://$DOMAIN/health"
