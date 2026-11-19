#!/usr/bin/env bash
# Installs (or updates) CSE Advisor on a Raspberry Pi running 64-bit Raspberry Pi OS / Debian.
#
#   bash install.sh                          # uses ~/cse-advisor-pi.tar.gz
#   bash install.sh /path/to/package.tar.gz
#   bash install.sh --replace-db             # overwrite the Pi's database with the package's (first install keeps the package's anyway)
#
# Safe to run again for an update: the code is replaced, the Pi's database and .env are kept.
set -euo pipefail

PKG="$HOME/cse-advisor-pi.tar.gz"
REPLACE_DB=0
for a in "$@"; do
  case "$a" in
    --replace-db) REPLACE_DB=1 ;;
    *) PKG="$a" ;;
  esac
done
ME="$(id -un)"
APP="$HOME/cse-advisor"
DATA="$HOME/CSE-Advisor-data"
BACKUPS="$HOME/CSE-Advisor-backups"
SVC="cse-advisor"
say() { printf '\n\033[1;33m== %s\033[0m\n' "$*"; }

[ "$(id -u)" -ne 0 ] || { echo "Run this as your normal user, not root (it uses sudo where it must)."; exit 1; }
[ -f "$PKG" ] || { echo "Package not found: $PKG (copy cse-advisor-pi.tar.gz to the Pi first)."; exit 1; }
case "$(uname -m)" in aarch64|arm64) ;; *) echo "Note: this is $(uname -m), not 64-bit ARM. Continuing." ;; esac

say "1/8 System packages"
sudo apt-get update -y
sudo apt-get install -y python3 python3-venv python3-pip sqlite3 curl ca-certificates tar
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' || { echo "Python 3.11 or newer is needed (found $(python3 -V)). Use Raspberry Pi OS Bookworm or newer."; exit 1; }
echo "Python $(python3 -V | cut -d' ' -f2) on $(uname -m)"

say "2/8 Colombo time zone (the app's schedule and the market hours use it)"
sudo timedatectl set-timezone Asia/Colombo

say "3/8 Unpacking the package"
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
tar -xzf "$PKG" -C "$STAGE"
[ -d "$STAGE/backend/src" ] && [ -f "$STAGE/frontend/dist/index.html" ] || { echo "This does not look like a CSE Advisor package."; exit 1; }
sudo systemctl stop "$SVC" 2>/dev/null || true
mkdir -p "$APP/backend" "$APP/frontend" "$DATA" "$BACKUPS"
KEEP_ENV=""
if [ -f "$APP/backend/.env" ]; then KEEP_ENV="$STAGE/env.keep"; cp "$APP/backend/.env" "$KEEP_ENV"; fi
rm -rf "$APP/backend/src" "$APP/backend/config" "$APP/backend/pyproject.toml" "$APP/frontend/dist"
cp -a "$STAGE/backend/." "$APP/backend/"
cp -a "$STAGE/frontend/." "$APP/frontend/"
if [ -n "$KEEP_ENV" ]; then cp "$KEEP_ENV" "$APP/backend/.env"; echo "Kept the Pi's existing .env"; fi
[ -f "$APP/backend/.env" ] || { cp "$APP/backend/.env.example" "$APP/backend/.env"; echo "No .env in the package: made one from .env.example (add your Telegram token)."; }

say "4/8 Database"
if [ -f "$STAGE/cse_advisor.db" ]; then
  if [ -f "$DATA/cse_advisor.db" ] && [ "$REPLACE_DB" -eq 0 ]; then
    echo "The Pi already has a database: kept it (pass --replace-db to overwrite it with the package's)."
  else
    if [ -f "$DATA/cse_advisor.db" ]; then cp "$DATA/cse_advisor.db" "$DATA/before-replace-$(date +%Y%m%d-%H%M%S).db"; fi
    rm -f "$DATA/cse_advisor.db-wal" "$DATA/cse_advisor.db-shm"
    cp "$STAGE/cse_advisor.db" "$DATA/cse_advisor.db"
    echo "Installed the database ($(du -h "$DATA/cse_advisor.db" | cut -f1))"
  fi
else
  echo "No database in the package (a code-only update): the Pi's own database is untouched."
fi
sqlite3 "$DATA/cse_advisor.db" 'PRAGMA integrity_check;' 2>/dev/null | head -1 || true

say "5/8 Python environment (the first install downloads a lot and can take 10-20 minutes)"
[ -x "$APP/.venv/bin/python" ] || python3 -m venv "$APP/.venv"
"$APP/.venv/bin/pip" install --upgrade pip wheel
"$APP/.venv/bin/pip" install -e "$APP/backend"

say "6/8 Settings for the Pi"
ENVF="$APP/backend/.env"
sed -i -E '/^(CSE_DATA_DIR|HOST|PORT|DATABASE_URL)=/d' "$ENVF"
{ echo "CSE_DATA_DIR=$DATA"; echo "HOST=127.0.0.1"; } >> "$ENVF"                     # Tailscale reaches it through `tailscale serve`; nothing else can
# fewer nightly copies on the SD card, and the weekly zip goes to its own folder (copy it off the Pi now and then)
sed -i -E "s/^  keep: 14( |$)/  keep: 5\1/; s|^  offsite_dir: \"\"|  offsite_dir: \"$BACKUPS\"|" "$APP/backend/config/settings.yaml"
# keep the system log in memory: an SD card dislikes constant small writes (the app's log is `journalctl -u $SVC` until the next reboot)
sudo mkdir -p /etc/systemd/journald.conf.d
printf '[Journal]\nStorage=volatile\nRuntimeMaxUse=50M\n' | sudo tee /etc/systemd/journald.conf.d/volatile.conf >/dev/null
sudo systemctl restart systemd-journald || true

say "7/8 Service (starts at boot, restarts itself if it stops)"
sudo tee "/etc/systemd/system/$SVC.service" >/dev/null <<EOF
[Unit]
Description=CSE Advisor
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$ME
WorkingDirectory=$APP/backend
ExecStart=$APP/.venv/bin/python -m cse_advisor.main
Restart=always
RestartSec=10
TimeoutStopSec=30
Environment=PYTHONUNBUFFERED=1
OOMScoreAdjust=-300

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable "$SVC"
sudo systemctl restart "$SVC"

say "8/8 Waiting for the app to answer"
code=000
for _ in $(seq 1 60); do
  code="$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8000/api/health || true)"
  [ "$code" = "200" ] && break
  sleep 3
done
if [ "$code" = "200" ]; then
  echo "CSE Advisor is running on this Pi."
  curl -s http://127.0.0.1:8000/api/health | head -c 160; echo
else
  echo "It has not answered yet. Look at: journalctl -u $SVC -n 60 --no-pager"
fi
cat <<EOF

Useful commands
  systemctl status $SVC          is it running?
  journalctl -u $SVC -f          follow its log (Ctrl-C to stop)
  sudo systemctl restart $SVC    restart it
  curl -s localhost:8000/api/health

Next: private access from your laptop and phone (see README.md, step 4: Tailscale).
EOF
