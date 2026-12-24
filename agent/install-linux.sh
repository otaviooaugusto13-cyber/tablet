#!/usr/bin/env bash
# Instala a telemetria como serviço systemd --user (Ubuntu/Kali/Raspberry Pi OS). NÃO use sudo.
# Uso: bash agent/install-linux.sh [agent-id]      (padrão: notebook)
set -euo pipefail
[ "$(id -u)" -ne 0 ] || { echo "Rode como usuário comum, sem sudo."; exit 1; }
ID="${1:-notebook}"
DIR="$(cd "$(dirname "$0")" && pwd)"
[ -x "$DIR/.venv/bin/pip" ] || python3 -m venv "$DIR/.venv"      # venv: respeita a PEP 668
"$DIR/.venv/bin/pip" install -q -r "$DIR/requirements-telemetry.txt"

read -rsp "CC_AGENT_KEY de $ID (Enter = manter o .env atual): " KEY; echo
if [ -n "$KEY" ]; then
  (umask 077; printf 'CC_HUB_URL=https://command-center-hub.onrender.com\nCC_AGENT_ID=%s\nCC_AGENT_KEY=%s\n' "$ID" "$KEY" > "$DIR/.env")
fi
[ -f "$DIR/.env" ] || { echo "Sem .env e sem chave."; exit 1; }
chmod 600 "$DIR/.env"

mkdir -p "$HOME/.config/systemd/user"
cat > "$HOME/.config/systemd/user/cc-telemetry.service" <<UNIT
[Unit]
Description=Command Center - telemetria

[Service]
WorkingDirectory=$DIR
ExecStart="$DIR/.venv/bin/python" -m telemetry
Restart=always
RestartSec=10

[Install]
WantedBy=default.target
UNIT
systemctl --user daemon-reload
systemctl --user enable cc-telemetry.service
systemctl --user restart cc-telemetry.service
loginctl enable-linger "$USER" || echo "Aviso: rode 'sudo loginctl enable-linger $USER' para iniciar sem login."
echo "Pronto. Logs: journalctl --user -u cc-telemetry -f"
