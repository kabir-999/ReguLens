#!/usr/bin/env bash
# Creates a self-signed certificate for LOCAL use only. Use a CA-issued certificate in production.
set -euo pipefail
dir="$(cd "$(dirname "$0")/.." && pwd)/infrastructure/nginx/certs"
host="${1:-localhost}"
mkdir -p "$dir"
if [[ -f "$dir/fullchain.pem" ]]; then echo "Certificate already exists in $dir"; exit 0; fi
openssl req -x509 -nodes -newkey rsa:2048 -days 30 \
  -keyout "$dir/privkey.pem" -out "$dir/fullchain.pem" \
  -subj "/CN=$host" -addext "subjectAltName=DNS:$host,IP:127.0.0.1"
chmod 600 "$dir/privkey.pem"
echo "Self-signed certificate for $host written to $dir (valid 30 days)."
