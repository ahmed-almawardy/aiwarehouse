#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CERT_DIR="${1:-$PROJECT_ROOT/deploy/nginx/certs/local}"

if ! command -v openssl >/dev/null 2>&1; then
  echo "OpenSSL is required. Install it with your operating system package manager." >&2
  exit 1
fi

if [[ -e "$CERT_DIR/rootCA.key" || -e "$CERT_DIR/server.key" ]]; then
  echo "Refusing to overwrite existing private keys in: $CERT_DIR" >&2
  echo "Back them up securely or choose a new output directory." >&2
  exit 1
fi

umask 077
mkdir -p "$CERT_DIR"

cat > "$CERT_DIR/root-ca.cnf" <<'CONFIG'
[req]
distinguished_name = root_dn
x509_extensions = v3_ca
prompt = no

[root_dn]
CN = AI Warehouse Local Development Root CA
O = AI Warehouse Local Development Only

[v3_ca]
basicConstraints = critical, CA:TRUE, pathlen:0
keyUsage = critical, keyCertSign, cRLSign
subjectKeyIdentifier = hash
CONFIG

cat > "$CERT_DIR/server.cnf" <<'CONFIG'
[req]
distinguished_name = server_dn
prompt = no

[server_dn]
CN = localhost
O = AI Warehouse Local Development Only

[v3_server]
basicConstraints = critical, CA:FALSE
keyUsage = critical, digitalSignature, keyEncipherment
extendedKeyUsage = serverAuth
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid,issuer
subjectAltName = @alt_names

[alt_names]
DNS.1 = localhost
DNS.2 = aiwarehouse.local
IP.1 = 127.0.0.1
IP.2 = ::1
CONFIG

# The private local CA outlives its three-year server leaf certificate.
# The root private key must never be copied to clients or committed to Git.
openssl req -x509 -newkey rsa:4096 -sha256 -nodes \
  -keyout "$CERT_DIR/rootCA.key" \
  -out "$CERT_DIR/rootCA.crt" \
  -days 1100 \
  -config "$CERT_DIR/root-ca.cnf"

openssl req -new -newkey rsa:2048 -nodes \
  -keyout "$CERT_DIR/server.key" \
  -out "$CERT_DIR/server.csr" \
  -config "$CERT_DIR/server.cnf"

openssl x509 -req \
  -in "$CERT_DIR/server.csr" \
  -CA "$CERT_DIR/rootCA.crt" \
  -CAkey "$CERT_DIR/rootCA.key" \
  -CAcreateserial \
  -out "$CERT_DIR/server.crt" \
  -days 1095 \
  -sha256 \
  -extfile "$CERT_DIR/server.cnf" \
  -extensions v3_server

chmod 600 "$CERT_DIR/rootCA.key" "$CERT_DIR/server.key"
chmod 644 "$CERT_DIR/rootCA.crt" "$CERT_DIR/server.crt"
rm -f "$CERT_DIR/server.csr" "$CERT_DIR/rootCA.srl"

openssl verify -CAfile "$CERT_DIR/rootCA.crt" -verify_hostname localhost "$CERT_DIR/server.crt"
echo
echo "Local certificate files created in: $CERT_DIR"
echo "  Trust on each client device: $CERT_DIR/rootCA.crt"
echo "  Nginx certificate:           $CERT_DIR/server.crt"
echo "  Nginx private key:           $CERT_DIR/server.key"
echo
echo "Do NOT share rootCA.key or server.key. Do NOT use this local CA for public production." 
