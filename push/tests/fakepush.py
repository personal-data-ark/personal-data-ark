"""A fake push service for the tests, and the checks a real one makes.

Run as a script (standard library alone, so it runs in the plain Python image on the tests'
internal network): it answers every POST with 201 and keeps each request (path, headers, body in
base64) in a JSON file. A request to a path ending in `/gone` gets 410, as a push service answers
for a subscription that ended.

`check` is what the tests do with a kept request: the VAPID token's signature (ES256) under the key
the request names, the key being this machine's, the claims (`aud` the service's origin, `sub` the
contact), and the payload decrypted with the subscription's own private key (aes128gcm).
"""

from __future__ import annotations

import base64
import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer


def b64(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def check(request: dict, *, vapid_public: str, sub_private, auth: bytes, origin: str, contact: str) -> dict:
    """The payload of a kept request, after checking it as a push service would; AssertionError if not."""
    import http_ece
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec, utils

    headers = {k.lower(): v for k, v in request["headers"].items()}
    scheme, _, params = headers["authorization"].partition(" ")
    assert scheme == "vapid", headers["authorization"][:12]
    fields = dict(part.strip().split("=", 1) for part in params.split(","))
    assert fields["k"] == vapid_public, "signed with this machine's VAPID key"
    head, claims, signature = fields["t"].split(".")
    assert json.loads(b64(head)) == {"typ": "JWT", "alg": "ES256"}
    key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), b64(fields["k"]))
    raw = b64(signature)
    der = utils.encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
    key.verify(der, f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))  # raises if forged
    claims = json.loads(b64(claims))
    assert claims["aud"] == origin and claims["sub"] == contact and isinstance(claims["exp"], int), claims
    assert headers["content-encoding"] == "aes128gcm" and int(headers["ttl"]) > 0
    body = base64.b64decode(request["body"])
    return json.loads(http_ece.decrypt(body, private_key=sub_private, auth_secret=auth, version="aes128gcm"))


def main(port: int, out: str) -> None:
    kept: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or "0"))
            kept.append({"path": self.path, "headers": dict(self.headers.items()),
                         "body": base64.b64encode(body).decode()})
            with open(out, "w", encoding="utf-8") as f:
                json.dump(kept, f)
            self.send_response(410 if self.path.endswith("/gone") else 201)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, fmt, *args):
            pass

    HTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    main(int(sys.argv[1]), sys.argv[2])
