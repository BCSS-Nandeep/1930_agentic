#!/usr/bin/env bash
# Single public port: HTTPS :3004 → uvicorn :8000 (for browser mic secure context).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CERT_DIR="${ROOT}/data/certs"
CERT="${CERT_DIR}/gama-3004.crt"
KEY="${CERT_DIR}/gama-3004.key"
LOG_DIR="${ROOT}/logs"
mkdir -p "$CERT_DIR" "$LOG_DIR"

if [[ ! -f "$CERT" || ! -f "$KEY" ]]; then
  openssl req -x509 -newkey rsa:2048 -sha256 -days 825 -nodes \
    -keyout "$KEY" -out "$CERT" \
    -subj "/CN=103.211.36.242" \
    -addext "subjectAltName=IP:103.211.36.242,IP:192.168.3.10,DNS:localhost"
  echo "Generated self-signed cert: $CERT"
fi

exec python3 "${ROOT}/scripts/port3004_https_proxy.py" \
  --listen 0.0.0.0 --port 3004 \
  --upstream http://127.0.0.1:8000 \
  --cert "$CERT" --key "$KEY"
