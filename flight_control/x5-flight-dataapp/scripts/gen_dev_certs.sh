#!/usr/bin/env bash
set -euo pipefail

output=${1:-generated/certs}
mkdir -p "$output"
chmod 700 "$output"

openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 -out "$output/ca.key" >/dev/null 2>&1
openssl req -x509 -new -key "$output/ca.key" -sha256 -days 3650 \
  -subj "/CN=S600 Local Development CA" -out "$output/ca.crt"

for identity in server observer developer controller supervisor admin unknown; do
  openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 \
    -out "$output/$identity.key" >/dev/null 2>&1
  openssl req -new -key "$output/$identity.key" -subj "/CN=$identity" \
    -out "$output/$identity.csr"
  if [[ "$identity" == "server" ]]; then
    extensions=$(printf 'subjectAltName=DNS:localhost,IP:127.0.0.1\nextendedKeyUsage=serverAuth\n')
  else
    extensions=$(printf 'extendedKeyUsage=clientAuth\n')
  fi
  openssl x509 -req -in "$output/$identity.csr" -CA "$output/ca.crt" \
    -CAkey "$output/ca.key" -CAcreateserial -days 825 -sha256 \
    -extfile <(printf '%s\n' "$extensions") -out "$output/$identity.crt" >/dev/null 2>&1
  chmod 600 "$output/$identity.key"
  rm -f "$output/$identity.csr"
done

chmod 600 "$output/ca.key"
printf 'Development certificates written to %s\n' "$output"
