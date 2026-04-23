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

## Catatan

- Manager ini menarik template dari repo Supabase Docker official (`docker-compose.yml` + `.env.example`).
- Untuk production publik, gunakan reverse proxy HTTPS di depan port gateway instance.
