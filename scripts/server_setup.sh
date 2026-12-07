#!/usr/bin/env bash
# One-command setup for the Order Block live server (AWS Lightsail, Ubuntu 22.04/24.04).
#
#   curl -fsSL https://raw.githubusercontent.com/dinankarparmar1/Dropoutweb/feature/orderblock-terminal/scripts/server_setup.sh | bash
#
# Asks for your keys once (typed input is hidden for secrets), installs everything,
# and starts a service that runs every weekday by itself.
set -euo pipefail

REPO="https://github.com/dinankarparmar1/Dropoutweb.git"
BRANCH="${OB_BRANCH:-feature/orderblock-terminal}"
DIR="$HOME/dropoutweb"

echo "== 1/5  System packages"
sudo apt-get update -qq
sudo apt-get install -y -qq git python3 python3-requests >/dev/null
sudo timedatectl set-timezone Asia/Kolkata || true

# small Lightsail plans have little RAM - add 1 GB swap once
if ! swapon --show | grep -q swapfile; then
  echo "== adding 1 GB swap"
  sudo fallocate -l 1G /swapfile && sudo chmod 600 /swapfile
  sudo mkswap /swapfile >/dev/null && sudo swapon /swapfile
  echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
fi

echo "== 2/5  Code"
if [ -d "$DIR/.git" ]; then
  git -C "$DIR" fetch -q origin "$BRANCH" && git -C "$DIR" checkout -q "$BRANCH" && git -C "$DIR" pull -q
else
  git clone -q -b "$BRANCH" "$REPO" "$DIR"
fi

ENV="$DIR/.env.kite"
if [ ! -f "$ENV" ]; then
  echo "== 3/5  Keys (sirf is server par save honge)"
  ask()  { local v; read -r  -p "$1: " v </dev/tty; echo "$v"; }
  asks() { local v; read -rs -p "$1 (hidden): " v </dev/tty; echo >&2; echo "$v"; }
  KITE_API_KEY=$(ask "Kite API key")
  KITE_API_SECRET=$(asks "Kite API secret")
  FIREBASE_API_KEY=$(ask "Firebase apiKey")
  FIREBASE_DB_URL=$(ask "Firebase databaseURL (https://....firebasedatabase.app)")
  FIREBASE_WRITER_EMAIL=$(ask "Firebase writer email")
  FIREBASE_WRITER_PASSWORD=$(asks "Firebase writer password")
  ADMIN_EMAILS=$(ask "Aapka Gmail (admin)")
  FAMILY_EMAILS=$(ask "Family Gmails, comma se alag (papa,bhai)")
  umask 077
  cat > "$ENV" <<EOT
KITE_API_KEY=$KITE_API_KEY
KITE_API_SECRET=$KITE_API_SECRET
FIREBASE_API_KEY=$FIREBASE_API_KEY
FIREBASE_DB_URL=$FIREBASE_DB_URL
FIREBASE_WRITER_EMAIL=$FIREBASE_WRITER_EMAIL
FIREBASE_WRITER_PASSWORD=$FIREBASE_WRITER_PASSWORD
ADMIN_EMAILS=$ADMIN_EMAILS
FAMILY_EMAILS=$FAMILY_EMAILS
LIVE_EVERY=30
TICK_EVERY=2
EOT
  chmod 600 "$ENV"
else
  echo "== 3/5  Keys: $ENV already exists (edit with: nano $ENV)"
fi

echo "== 4/5  Service"
sudo tee /etc/systemd/system/orderblock.service >/dev/null <<EOT
[Unit]
Description=Order Block live engine (Kite -> Firebase)
After=network-online.target
Wants=network-online.target

[Service]
User=$USER
WorkingDirectory=$DIR
Environment=TZ=Asia/Kolkata
Environment=PYTHONUNBUFFERED=1
ExecStart=/usr/bin/python3 $DIR/scripts/server_daemon.py
Restart=always
RestartSec=20

[Install]
WantedBy=multi-user.target
EOT
sudo systemctl daemon-reload
sudo systemctl enable --now orderblock >/dev/null
sudo systemctl restart orderblock

echo "== 5/5  Firebase rules (copy into Firebase console > Realtime Database > Rules > Publish)"
cd "$DIR" && python3 scripts/run_kite.py --rules

echo
echo "DONE. Server chal raha hai."
echo "  Status/logs:  journalctl -u orderblock -f"
echo "  Update code:  bash $DIR/scripts/server_setup.sh"
echo "  Roz subah:    phone par dropouttraders.in/kite-login.html -> Login to Kite"
