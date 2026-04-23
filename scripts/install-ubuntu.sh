#!/usr/bin/env bash

set -Eeuo pipefail

APP_NAME="Supabase Dock Manager"
SERVICE_NAME="supabase-dock-manager"
SERVICE_USER="supabase-dock-manager"
SERVICE_GROUP="supabase-dock-manager"
REPO_URL="${REPO_URL:-https://github.com/EryrizalH/Supabase-dock-manager.git}"
INSTALL_DIR="${INSTALL_DIR:-/opt/supabase-dock-manager}"
APP_PORT="${APP_PORT:-8787}"
GIT_REF="${GIT_REF:-main}"
DEFAULT_HOST_OVERRIDE="${DEFAULT_HOST:-}"
BOOTSTRAP_FILE_BASENAME="bootstrap-admin.txt"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_SERVICE_TEMPLATE="$SCRIPT_DIR/../deploy/supabase-dock-manager.service"

log() {
  printf '[INFO] %s\n' "$*"
}

warn() {
  printf '[WARN] %s\n' "$*" >&2
}

fail() {
  printf '[ERROR] %s\n' "$*" >&2
  exit 1
}

require_root() {
  if [[ "${EUID}" -ne 0 ]]; then
    fail "Jalankan installer ini sebagai root atau via sudo."
  fi
}

check_ubuntu() {
  [[ -r /etc/os-release ]] || fail "Tidak bisa membaca /etc/os-release."
  # shellcheck disable=SC1091
  . /etc/os-release

  [[ "${ID:-}" == "ubuntu" ]] || fail "Installer ini khusus Ubuntu."
  local version="${VERSION_ID:-0}"
  local major="${version%%.*}"
  if [[ -z "$major" || "$major" -lt 22 ]]; then
    fail "Installer ini membutuhkan Ubuntu 22.04 atau lebih baru."
  fi
}

detect_server_ip() {
  if [[ -n "$DEFAULT_HOST_OVERRIDE" ]]; then
    printf '%s\n' "$DEFAULT_HOST_OVERRIDE"
    return
  fi

  local ip=""
  if command -v hostname >/dev/null 2>&1; then
    ip="$(hostname -I 2>/dev/null | awk '{print $1}')"
  fi
  if [[ -z "$ip" ]] && command -v ip >/dev/null 2>&1; then
    ip="$(ip route get 1.1.1.1 2>/dev/null | awk '/src/ {for (i = 1; i <= NF; i++) if ($i == "src") {print $(i + 1); exit}}')"
  fi
  printf '%s\n' "${ip:-127.0.0.1}"
}

install_packages() {
  export DEBIAN_FRONTEND=noninteractive
  log "Update apt package index"
  apt-get update -y

  log "Install dependency host"
  apt-get install -y \
    ca-certificates \
    curl \
    git \
    python3 \
    python3-pip \
    python3-venv \
    openssl \
    jq \
    docker.io

  if ! docker compose version >/dev/null 2>&1; then
    if apt-cache show docker-compose-plugin >/dev/null 2>&1; then
      apt-get install -y docker-compose-plugin
    elif apt-cache show docker-compose-v2 >/dev/null 2>&1; then
      apt-get install -y docker-compose-v2
    else
      fail "Docker Compose plugin tidak tersedia di apt repository host ini."
    fi
  fi

  systemctl enable --now docker
  systemctl is-active --quiet docker || fail "Service docker gagal aktif."
}

ensure_service_user() {
  if ! getent group docker >/dev/null 2>&1; then
    groupadd --system docker
  fi

  if ! getent group "$SERVICE_GROUP" >/dev/null 2>&1; then
    groupadd --system "$SERVICE_GROUP"
  fi

  if ! id -u "$SERVICE_USER" >/dev/null 2>&1; then
    useradd \
      --system \
      --gid "$SERVICE_GROUP" \
      --groups docker \
      --home-dir "$INSTALL_DIR" \
      --shell /usr/sbin/nologin \
      "$SERVICE_USER"
  else
    usermod -aG docker "$SERVICE_USER"
  fi
}

checkout_repo() {
  mkdir -p "$(dirname "$INSTALL_DIR")"

  if [[ -d "$INSTALL_DIR/.git" ]]; then
    log "Update repo di $INSTALL_DIR"
    git -C "$INSTALL_DIR" fetch --tags origin
  else
    log "Clone repo ke $INSTALL_DIR"
    rm -rf "$INSTALL_DIR"
    git clone "$REPO_URL" "$INSTALL_DIR"
  fi

  git -C "$INSTALL_DIR" checkout "$GIT_REF"
  git -C "$INSTALL_DIR" pull --ff-only origin "$GIT_REF"
}

setup_python_env() {
  log "Siapkan virtualenv Python"
  python3 -m venv "$INSTALL_DIR/.venv"
  "$INSTALL_DIR/.venv/bin/pip" install --upgrade pip setuptools wheel
  "$INSTALL_DIR/.venv/bin/pip" install -e "$INSTALL_DIR"
}

ensure_runtime_dirs() {
  mkdir -p "$INSTALL_DIR/data"
  chown -R "$SERVICE_USER:$SERVICE_GROUP" "$INSTALL_DIR"
}

ensure_env_file() {
  local env_file="$INSTALL_DIR/.env"
  local example_file="$INSTALL_DIR/.env.example"
  local default_host
  default_host="$(detect_server_ip)"

  if [[ ! -f "$env_file" ]]; then
    log "Buat .env production"
    cp "$example_file" "$env_file"
  else
    log "Pertahankan .env existing dan isi key yang belum ada"
  fi

  local secret_key
  secret_key="$(openssl rand -hex 32)"

  python3 - "$env_file" "$default_host" "$secret_key" <<'PY'
from pathlib import Path
import sys

env_path = Path(sys.argv[1])
default_host = sys.argv[2]
secret_key = sys.argv[3]

updates = {
    "APP_NAME": "Supabase Dock Manager",
    "APP_ENV": "production",
    "SECRET_KEY": secret_key,
    "DEFAULT_HOST": default_host,
    "PORT_MIN": "18000",
    "PORT_MAX": "19999",
    "ADMIN_USERNAME": "admin",
}

lines = []
if env_path.exists():
    lines = env_path.read_text(encoding="utf-8").splitlines()

existing = {}
for idx, line in enumerate(lines):
    stripped = line.strip()
    if not stripped or stripped.startswith("#") or "=" not in line:
        continue
    key, value = line.split("=", 1)
    existing[key] = (idx, value)

for key, value in updates.items():
    if key in existing:
        idx, current = existing[key]
        if key == "APP_ENV" and current != "production":
            lines[idx] = f"{key}=production"
        elif key == "DEFAULT_HOST" and (not current.strip() or current.strip() == "127.0.0.1"):
            lines[idx] = f"{key}={default_host}"
        elif key == "SECRET_KEY" and current.strip() in {"", "change-this", "change-this-in-production"}:
            lines[idx] = f"{key}={secret_key}"
    else:
        lines.append(f"{key}={value}")

env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
PY

  chmod 640 "$env_file"
  chown "$SERVICE_USER:$SERVICE_GROUP" "$env_file"
}

ensure_admin_bootstrap() {
  local bootstrap_file="$INSTALL_DIR/data/$BOOTSTRAP_FILE_BASENAME"
  local admin_check
  admin_check="$("$INSTALL_DIR/.venv/bin/python" - <<'PY'
from dock_manager.database import SessionLocal
from dock_manager.models import AdminUser
from dock_manager.config import settings

db = SessionLocal()
try:
    user = db.query(AdminUser).filter(AdminUser.username == settings.admin_username).first()
    print("present" if user else "missing")
finally:
    db.close()
PY
)"

  if [[ "$admin_check" == "present" ]]; then
    log "Admin bootstrap sudah ada, password tidak direset"
    return
  fi

  log "Generate password admin awal"
  local admin_password
  admin_password="$(openssl rand -base64 24 | tr -d '\n' | cut -c1-24)"
  "$INSTALL_DIR/.venv/bin/python" -m dock_manager init-admin --password "$admin_password"

  umask 177
  cat >"$bootstrap_file" <<EOF
Supabase Dock Manager bootstrap credentials
URL: http://$(detect_server_ip):$APP_PORT
Username: admin
Password: $admin_password
Generated at: $(date -u +"%Y-%m-%dT%H:%M:%SZ")
EOF
  chmod 600 "$bootstrap_file"
  chown root:root "$bootstrap_file"
}

install_systemd_unit() {
  local unit_path="/etc/systemd/system/$SERVICE_NAME.service"
  local default_host
  default_host="$(detect_server_ip)"

  if [[ -f "$REPO_SERVICE_TEMPLATE" ]]; then
    sed \
      -e "s|__INSTALL_DIR__|$INSTALL_DIR|g" \
      -e "s|__SERVICE_USER__|$SERVICE_USER|g" \
      -e "s|__SERVICE_GROUP__|$SERVICE_GROUP|g" \
      -e "s|__APP_PORT__|$APP_PORT|g" \
      "$REPO_SERVICE_TEMPLATE" >"$unit_path"
  else
    cat >"$unit_path" <<EOF
[Unit]
Description=Supabase Dock Manager
After=network-online.target docker.service
Wants=network-online.target
Requires=docker.service

[Service]
Type=simple
User=$SERVICE_USER
Group=$SERVICE_GROUP
SupplementaryGroups=docker
WorkingDirectory=$INSTALL_DIR
EnvironmentFile=$INSTALL_DIR/.env
ExecStart=$INSTALL_DIR/.venv/bin/python -m dock_manager run --host 0.0.0.0 --port $APP_PORT
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
  fi

  chmod 644 "$unit_path"
  systemctl daemon-reload
  systemctl enable --now "$SERVICE_NAME"
  systemctl is-active --quiet "$SERVICE_NAME" || fail "Service $SERVICE_NAME gagal aktif."

  log "Manager akan tersedia di http://$default_host:$APP_PORT"
}

run_preflight() {
  log "Jalankan preflight doctor"
  sudo -u "$SERVICE_USER" "$INSTALL_DIR/.venv/bin/python" -m dock_manager doctor
}

print_summary() {
  local default_host
  default_host="$(detect_server_ip)"
  local bootstrap_file="$INSTALL_DIR/data/$BOOTSTRAP_FILE_BASENAME"

  cat <<EOF

================ INSTALLATION COMPLETE ================
App              : $APP_NAME
Install dir      : $INSTALL_DIR
Service          : $SERVICE_NAME
Manager URL      : http://$default_host:$APP_PORT
Bootstrap user   : admin
Bootstrap file   : $bootstrap_file

Operational commands:
  systemctl status $SERVICE_NAME
  systemctl restart $SERVICE_NAME
  journalctl -u $SERVICE_NAME -n 100 --no-pager
=======================================================
EOF
}

main() {
  require_root
  check_ubuntu
  install_packages
  ensure_service_user
  checkout_repo
  setup_python_env
  ensure_runtime_dirs
  ensure_env_file
  ensure_admin_bootstrap
  install_systemd_unit
  run_preflight
  print_summary
}

main "$@"
