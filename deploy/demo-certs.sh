#!/bin/sh
# The demo's own certificate authority and the fake IMAP server's certificate, made once, so the
# demo's mail source reads the made-up mailbox over TLS with its certificate checked, as it would
# a real one. Made-up and local: the authority signs this one certificate and its key is deleted
# right after; it is trusted by the demo's sources container alone (its CA file), never by this
# machine. Run by the compose file's `demo-certs` service (no network), and by the tests.
#
#   sh demo-certs.sh CA_DIR TLS_DIR [NAME...]     NAME: the server's host names (default fake-imap)
#
# CA_DIR gets ca.crt (what the sources container trusts); TLS_DIR gets server.crt and server.key
# (what the fake server serves). Existing files are kept, so a restart changes nothing, until
# either certificate has expired or expires within 30 days: then both are made again (the
# authority's key is gone, so a new authority signs a new certificate).
# PDA_DEMO_CERT_DAYS sets the server certificate's life (825 days; the tests make a short one).
set -eu

ca_dir=$1
tls_dir=$2
shift 2
[ "$#" -gt 0 ] || set -- fake-imap
days=${PDA_DEMO_CERT_DAYS:-825}
renew_within=2592000   # 30 days, in seconds

if [ -s "$ca_dir/ca.crt" ] && [ -s "$tls_dir/server.crt" ] && [ -s "$tls_dir/server.key" ]; then
    if openssl x509 -checkend "$renew_within" -noout -in "$tls_dir/server.crt" >/dev/null 2>&1 &&
       openssl x509 -checkend "$renew_within" -noout -in "$ca_dir/ca.crt" >/dev/null 2>&1; then
        echo "demo-certs: already made"
        exit 0
    fi
    echo "demo-certs: a certificate has expired or expires within 30 days; making both again"
fi

mkdir -p "$ca_dir" "$tls_dir"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

san=""
for name in "$@"; do
    san="${san:+$san,}DNS:$name"
done

openssl req -x509 -newkey rsa:2048 -nodes -sha256 -days 3650 -subj "/CN=Personal Data Ark demo CA" \
    -keyout "$work/ca.key" -out "$work/ca.crt" \
    -addext "basicConstraints=critical,CA:TRUE" -addext "keyUsage=critical,keyCertSign,cRLSign" \
    -addext "subjectKeyIdentifier=hash" 2>/dev/null
openssl req -newkey rsa:2048 -nodes -sha256 -subj "/CN=$1" \
    -keyout "$work/server.key" -out "$work/server.csr" 2>/dev/null
cat > "$work/server.ext" <<EOF
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=$san
subjectKeyIdentifier=hash
authorityKeyIdentifier=keyid,issuer
EOF
openssl x509 -req -sha256 -days "$days" -in "$work/server.csr" -CA "$work/ca.crt" -CAkey "$work/ca.key" \
    -CAcreateserial -extfile "$work/server.ext" -out "$work/server.crt" 2>/dev/null

cp "$work/server.key" "$tls_dir/server.key"
chmod 600 "$tls_dir/server.key"
cp "$work/server.crt" "$tls_dir/server.crt"
cp "$work/ca.crt" "$ca_dir/ca.crt"
chmod 644 "$tls_dir/server.crt" "$ca_dir/ca.crt"
echo "demo-certs: made the demo's authority and the fake IMAP server's certificate ($san)"
