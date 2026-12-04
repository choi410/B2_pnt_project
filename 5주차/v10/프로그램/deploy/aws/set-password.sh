#!/usr/bin/env bash
# Set (or change) the shared team password in front of the app, then reload Caddy.
#   sudo bash /opt/pnt-v10/app/deploy/aws/set-password.sh          # set/change password (turns it on)
#   sudo bash /opt/pnt-v10/app/deploy/aws/set-password.sh --off    # no password: anyone with the URL gets in
#   sudo bash /opt/pnt-v10/app/deploy/aws/set-password.sh --on     # back on with the stored password
# --render-only rewrites /etc/caddy/Caddyfile from the stored state without asking.
set -euo pipefail
APP=/opt/pnt-v10/app
HOST="$(cat /etc/pnt-v10/host)"
AUTH_USER="$(cat /etc/pnt-v10/auth-user)"
case "${1:-}" in
  --off) touch /etc/pnt-v10/auth-off ;;
  --on) rm -f /etc/pnt-v10/auth-off ;;
  --render-only) ;;
  *)
    read -rsp "Team password (12+ chars): " PASS; echo
    read -rsp "Again: " PASS2; echo
    [ "$PASS" = "$PASS2" ] || { echo "Passwords differ."; exit 1; }
    [ ${#PASS} -ge 12 ] || { echo "Use at least 12 characters."; exit 1; }
    caddy hash-password --plaintext "$PASS" > /etc/pnt-v10/caddy-hash
    chmod 600 /etc/pnt-v10/caddy-hash
    rm -f /etc/pnt-v10/auth-off ;;
esac
HASH="$(cat /etc/pnt-v10/caddy-hash)"
sed -e "s|__PNT_HOST__|$HOST|" -e "s|__PNT_USER__|$AUTH_USER|" -e "s|__PNT_PASSWORD_HASH__|$HASH|" \
  "$APP/deploy/aws/Caddyfile" > /etc/caddy/Caddyfile.new
if [ -f /etc/pnt-v10/auth-off ]; then
  # Drop the basic_auth block (from its line to the matching closing brace).
  awk '/^\tbasic_auth \{/{skip=1;next} skip&&/^\t\}/{skip=0;next} !skip' /etc/caddy/Caddyfile.new > /etc/caddy/Caddyfile.tmp
  mv /etc/caddy/Caddyfile.tmp /etc/caddy/Caddyfile.new
fi
mv /etc/caddy/Caddyfile.new /etc/caddy/Caddyfile
caddy validate --config /etc/caddy/Caddyfile >/dev/null
systemctl reload caddy 2>/dev/null || systemctl restart caddy
if [ -f /etc/pnt-v10/auth-off ]; then echo "Password OFF: https://$HOST/ is open to anyone."
else echo "Password ON: log in at https://$HOST/ as '$AUTH_USER'."; fi
