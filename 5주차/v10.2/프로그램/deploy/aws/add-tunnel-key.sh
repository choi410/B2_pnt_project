#!/usr/bin/env bash
# Allow the AI PC's tunnel key, for the reverse tunnel only (127.0.0.1:8786 on this server, no shell).
#   sudo bash /opt/pnt-v8/app/deploy/aws/add-tunnel-key.sh 'ssh-ed25519 AAAA... pnt-v8-tunnel'
set -euo pipefail
KEY="${1:?usage: add-tunnel-key.sh '<contents of tunnel_ed25519.pub>'}"
[[ "$KEY" =~ ^ssh-(ed25519|rsa)\ [A-Za-z0-9+/=]+(\ .*)?$ ]] || { echo "Not a public key line."; exit 1; }
install -d -m 700 -o pnt-tunnel -g pnt-tunnel /var/lib/pnt-tunnel/.ssh
echo "restrict,port-forwarding,permitlisten=\"127.0.0.1:8786\",command=\"/bin/false\" $KEY" > /var/lib/pnt-tunnel/.ssh/authorized_keys
chown pnt-tunnel:pnt-tunnel /var/lib/pnt-tunnel/.ssh/authorized_keys
chmod 600 /var/lib/pnt-tunnel/.ssh/authorized_keys
echo "Tunnel key set."
