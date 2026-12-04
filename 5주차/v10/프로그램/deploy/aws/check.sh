#!/usr/bin/env bash
# Health check on the server: web service, Caddy, and the AI engine on the PC.
#   sudo bash /opt/pnt-v10/app/deploy/aws/check.sh
set -u
set -a; . /etc/pnt-v10/pnt-v10.env; set +a
ok(){ printf '  [OK]  %s\n' "$1"; }; bad(){ printf '  [!!]  %s\n' "$1"; }
systemctl is-active --quiet pnt-v10 && ok "pnt-v10 service running" || bad "pnt-v10 not running: journalctl -u pnt-v10 -n 50"
systemctl is-active --quiet caddy && ok "caddy running" || bad "caddy not running: journalctl -u caddy -n 50"
curl -fsS -m 5 http://127.0.0.1:8780/api/package-info >/dev/null \
  && ok "web answers on 127.0.0.1:8780" || bad "web does not answer on 127.0.0.1:8780"
if [ -n "${B2_ENGINE_URL:-}" ]; then
  curl -fsS -m 5 -H "Authorization: Bearer ${B2_ENGINE_API_KEY:-}" "$B2_ENGINE_URL/v1/models" >/dev/null \
    && ok "AI engine reachable at $B2_ENGINE_URL" || bad "AI engine NOT reachable at $B2_ENGINE_URL (PC on? Tailscale up? key right?)"
fi
