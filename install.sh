#!/usr/bin/env bash
set -euo pipefail
# Instala o morador na sessao grafica do usuario (systemd --user).
# Requer computer-use-linux rodando em 127.0.0.1:5200 (MCP).
CONF="$HOME/.config/morador"; BIN="$HOME/.local/bin"
mkdir -p "$CONF" "$BIN" "$HOME/.config/systemd/user"
install -m 755 morador.py "$BIN/morador-server"
install -m 755 morador-client.py "$BIN/morador"
if [ ! -s "$CONF/token" ]; then
  head -c 32 /dev/urandom | base64 | tr -d '\n' > "$CONF/token"
fi
chmod 600 "$CONF/token"
cat > "$HOME/.config/systemd/user/morador.service" <<EOF
[Unit]
Description=Morador local para agente de IA
After=graphical-session.target
[Service]
ExecStart=$BIN/morador-server
Environment=MORADOR_TOKEN_FILE=$CONF/token
Environment=MORADOR_OCR_PYTHON=${MORADOR_OCR_PYTHON:-$HOME/.local/share/morador-ocr-venv/bin/python}
Restart=on-failure
[Install]
WantedBy=default.target
EOF
systemctl --user daemon-reload
systemctl --user enable --now morador.service
echo "Morador instalado. Token em $CONF/token (600). Nao compartilhe."
echo "OCR opcional: crie o venv com RapidOCR e aponte MORADOR_OCR_PYTHON para ele."
echo "Clique fisico e uinput podem pedir permissao em /dev/input e /dev/uinput na sua sessao."
