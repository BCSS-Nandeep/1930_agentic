# Deployment

## Development (this PC)

No Docker. Use `.venv` + SQLite + local disk + local JWT.

Commands: see README.md.

GPU: 4 GB VRAM — do **not** start `docker-compose.gpu.yml` expecting Qwen-7B. Use a remote `LLM_BASE_URL` if you have one.

## Demo (AWS / GPU server)

1. Install Docker Engine + NVIDIA Container Toolkit.
2. Provision a **test** SIP number (Twilio, Exotel, or a lab PBX). Never the official 1930 number.
3. Set `.env` `DATABASE_URL` to Postgres, `S3_*` to MinIO, `LIVEKIT_*`, `LLM_BASE_URL`.
4. `docker compose up --build`
5. Put TLS in front (Caddy/nginx). Do not expose Keycloak admin or MinIO console publicly without lock-down.

## Future production

Out of scope. Would need HA Postgres, secret manager, WAF, authorized government integration specs, legal recording consent per jurisdiction, and a human fallback queue.
