# Supabase Dock Manager (Python)

Open source web UI untuk deploy dan mengelola multiple Supabase self-hosted berbasis Docker di satu server.

## Stack

- FastAPI + Jinja2 + HTMX
- SQLite + SQLAlchemy
- Docker Compose orchestration via Python

## Fitur V1

- Admin login lokal
- Deploy Supabase instance baru dari template official Supabase Docker
- Auto-generate host port triplet untuk Gateway, Postgres, dan Supavisor pooler
- Start/Stop/Restart instance
- Delete mode:
  - Preserve data (`docker compose down`)
  - Destroy data (`docker compose down -v` + hapus folder instance)
- Compose logs dan operation history

## Quick Start

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -e .[dev]
```

Inisialisasi admin awal:

```bash
python -m dock_manager init-admin
```

Cek dependency host:

```bash
python -m dock_manager doctor
```

Jalankan web UI:

```bash
python -m dock_manager run --host 0.0.0.0 --port 8787
```

Lalu buka `http://localhost:8787`.

## Install on Ubuntu 22+ VPS

Installer v1 ini fokus ke:

- Ubuntu 22.04+
- Docker + Docker Compose plugin
- Python virtualenv app install
- `systemd` service `supabase-dock-manager`
- akses langsung via `http://SERVER_IP:8787` tanpa Nginx/SSL

One-line bootstrap:

```bash
curl -fsSL https://raw.githubusercontent.com/EryrizalH/Supabase-dock-manager/main/scripts/install-ubuntu.sh | sudo bash
```

Dengan override opsional:

```bash
curl -fsSL https://raw.githubusercontent.com/EryrizalH/Supabase-dock-manager/main/scripts/install-ubuntu.sh | \
sudo INSTALL_DIR=/opt/supabase-dock-manager APP_PORT=8787 GIT_REF=main DEFAULT_HOST=YOUR_SERVER_IP bash
```

Yang dilakukan installer:

- validasi Ubuntu 22.04+
- install `git`, `curl`, `python3`, `python3-venv`, `python3-pip`, `docker`, dan Docker Compose plugin
- clone/update repo ke `/opt/supabase-dock-manager` default
- buat `.venv` lalu `pip install -e .`
- buat/patch `.env` production
- generate password admin awal otomatis jika admin belum ada
- simpan kredensial bootstrap ke `data/bootstrap-admin.txt` dengan permission root-only
- buat dan aktifkan `systemd` service

Port yang perlu dibuka:

- `8787/tcp` untuk web manager
- `18000-19999/tcp` untuk port instance Supabase yang dialokasikan otomatis

Output penting setelah instalasi:

- URL manager: `http://SERVER_IP:8787`
- file kredensial awal: `/opt/supabase-dock-manager/data/bootstrap-admin.txt`
- cek status service:

```bash
sudo systemctl status supabase-dock-manager
sudo systemctl restart supabase-dock-manager
```

Catatan perilaku installer:

- `INSTALL_DIR`, `APP_PORT`, `GIT_REF`, dan `DEFAULT_HOST` bisa dioverride via environment variable
- jika repo sudah ada, installer akan `fetch`, `checkout`, dan `pull`
- jika `.env` sudah ada, installer tidak overwrite penuh; hanya melengkapi nilai default yang masih kosong/placeholder
- jika admin `admin` sudah ada, installer tidak mereset password existing

## Catatan

- Manager ini menarik template dari repo Supabase Docker official (`docker-compose.yml` + `.env.example`).
- Untuk production publik, gunakan reverse proxy HTTPS di depan port gateway instance.
