#!/usr/bin/env bash
# One-time setup on a fresh Ubuntu 24.04 EC2/Lightsail instance (x86_64), run as a sudo user:
#   tar xzf pnt-v10-aws.tar.gz && sudo bash app/deploy/aws/setup-ec2.sh <public-host> [basic-auth-user]
# Re-running it updates the app code and keeps /var/lib/pnt-v10 (data) and /etc/pnt-v10 (settings).
set -euo pipefail

HOST="${1:?usage: setup-ec2.sh <public-host e.g. 3-35-1-2.sslip.io> [user]}"
AUTH_USER="${2:-pnt}"
SRC="$(cd "$(dirname "$0")/../.." && pwd)"   # the unpacked app folder
APP=/opt/pnt-v10/app
VENV=/opt/pnt-v10/venv

echo "== packages"
apt-get update -y
# fonts-nanum: the Excel preview and its highlight boxes are drawn with a Korean font (work/v3/sheet_preview.py).
apt-get install -y python3.12 python3.12-venv fonts-nanum curl debian-keyring debian-archive-keyring apt-transport-https gnupg rsync
if ! command -v caddy >/dev/null; then
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' > /etc/apt/sources.list.d/caddy-stable.list
  apt-get update -y && apt-get install -y caddy
fi

# 2GB swap so a 4GB instance survives torch/transformers loading peaks.
if [ ! -f /swapfile ]; then
  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
  echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

echo "== app files"
id pnt >/dev/null 2>&1 || useradd --system --home /opt/pnt-v10 --shell /usr/sbin/nologin pnt
mkdir -p "$APP" /var/lib/pnt-v10 /etc/pnt-v10
if [ "$SRC" != "$APP" ]; then rsync -a --delete --exclude 'b2-service/data/' "$SRC/" "$APP/"; fi
# First install only: bring the PC's data folder along if the package has one.
if [ -d "$SRC/b2-service/data/v10" ] && [ ! -e /var/lib/pnt-v10/meetings.sqlite3 ]; then
  cp -a "$SRC/b2-service/data/v10/." /var/lib/pnt-v10/
fi
chown -R pnt:pnt /var/lib/pnt-v10
chmod 700 /var/lib/pnt-v10

echo "== python"
[ -x "$VENV/bin/python" ] || python3.12 -m venv "$VENV"
"$VENV/bin/pip" install --upgrade pip
"$VENV/bin/pip" install -r "$APP/deploy/aws/requirements-cloud.txt"

echo "== settings"
if [ ! -f /etc/pnt-v10/pnt-v10.env ]; then
  sed "s/^B2_PUBLIC_HOST=.*/B2_PUBLIC_HOST=$HOST/" "$APP/deploy/aws/pnt-v10.env.example" > /etc/pnt-v10/pnt-v10.env
  echo "!! Edit /etc/pnt-v10/pnt-v10.env: B2_ENGINE_URL and B2_ENGINE_API_KEY"
fi
chown root:pnt /etc/pnt-v10/pnt-v10.env
chmod 640 /etc/pnt-v10/pnt-v10.env

echo "== web password for user '$AUTH_USER'"
echo "$HOST" > /etc/pnt-v10/host
echo "$AUTH_USER" > /etc/pnt-v10/auth-user
if [ ! -f /etc/pnt-v10/caddy-hash ]; then
  # Locked until set-password.sh is run: a random password nobody knows.
  caddy hash-password --plaintext "$(head -c 32 /dev/urandom | base64)" > /etc/pnt-v10/caddy-hash
  chmod 600 /etc/pnt-v10/caddy-hash
  echo "!! Site is locked. Set the team password: sudo bash $APP/deploy/aws/set-password.sh"
fi
bash "$APP/deploy/aws/set-password.sh" --render-only

echo "== AI tunnel account"
# The AI PC connects as pnt-tunnel and opens a reverse tunnel to 127.0.0.1:8786 here; the account can do nothing else.
id pnt-tunnel >/dev/null 2>&1 || useradd --system --create-home --home-dir /var/lib/pnt-tunnel --shell /usr/sbin/nologin pnt-tunnel
install -d -m 700 -o pnt-tunnel -g pnt-tunnel /var/lib/pnt-tunnel/.ssh
install -m 644 "$APP/deploy/aws/60-pnt-tunnel.conf" /etc/ssh/sshd_config.d/60-pnt-tunnel.conf
sshd -t && systemctl reload ssh

echo "== services"
install -m 644 "$APP/deploy/aws/pnt-v10.service" /etc/systemd/system/pnt-v10.service
systemctl daemon-reload
# v8 and v9 used the same local port (8780); keep it installed for rollback but stopped.
systemctl disable --now pnt-v9 pnt-v8 2>/dev/null || true
systemctl enable --now pnt-v10
systemctl restart pnt-v10 caddy

echo
echo "Done. Next:"
echo "  1) sudo bash $APP/deploy/aws/add-tunnel-key.sh '<AI PC tunnel_ed25519.pub 내용>'"
echo "  2) sudo nano /etc/pnt-v10/pnt-v10.env   (B2_ENGINE_API_KEY = AI PC engine-key.txt) && sudo systemctl restart pnt-v10"
echo "  3) on the AI PC: start-ai-engine-tunnel.ps1, then here: sudo bash $APP/deploy/aws/check.sh"
echo "  Open https://$HOST/"
