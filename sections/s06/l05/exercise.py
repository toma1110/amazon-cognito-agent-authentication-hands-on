#!/usr/bin/env python3
"""One-token, local-only Cognito M2M authorization demonstration."""

from __future__ import annotations

import argparse
import base64
import getpass
import json
import secrets
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import jwt


REGION = "ap-northeast-1"
STATUS_SCOPE = "faq/status.read"
SEARCH_SCOPE = "faq/search"
STATUS_DATA = {"status": "updated", "last_update": "2026-01-15T00:00:00Z"}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str,
                         headers: Any, newurl: str) -> None:
        return None


def no_proxy_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(
        urllib.request.ProxyHandler({}), NoRedirect()
    )


def fetch_json(url: str) -> dict[str, Any]:
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    with no_proxy_opener().open(request, timeout=15) as response:
        if response.status != 200:
            raise RuntimeError("HTTPS metadata request failed")
        return json.loads(response.read())


def expected_issuer(region: str, pool_id: str, issuer_type: str) -> str:
    if region != REGION:
        raise ValueError("This exercise is restricted to ap-northeast-1")
    if issuer_type == "ORIGINAL":
        host = f"cognito-idp.{region}.amazonaws.com"
    elif issuer_type == "UPDATED":
        host = f"issuer-cognito-idp.{region}.amazonaws.com"
    else:
        raise ValueError("Issuer type must be ORIGINAL or UPDATED")
    return f"https://{host}/{pool_id}"


def get_access_token(token_endpoint: str, client_id: str, secret: str) -> str:
    if not token_endpoint.startswith("https://"):
        raise ValueError("Token endpoint must use HTTPS")
    if urllib.parse.urlparse(token_endpoint).hostname is None:
        raise ValueError("Token endpoint host is invalid")
    basic = base64.b64encode(f"{client_id}:{secret}".encode()).decode("ascii")
    body = urllib.parse.urlencode({
        "grant_type": "client_credentials",
        "client_id": client_id,
        "scope": STATUS_SCOPE,
    }).encode("ascii")
    request = urllib.request.Request(
        token_endpoint,
        data=body,
        headers={
            "Authorization": f"Basic {basic}",
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        with no_proxy_opener().open(request, timeout=20) as response:
            if response.status != 200:
                raise RuntimeError("Token endpoint rejected the request")
            payload = json.loads(response.read())
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError) as exc:
        # Do not display HTTP bodies, URLs, headers, or exception details.
        raise RuntimeError("Token request failed; inspect configuration before retrying") from None
    token = payload.get("access_token")
    if not isinstance(token, str) or not token:
        raise RuntimeError("Token response did not contain an access token")
    return token


def verify_access_token(token: str, issuer: str, jwks_uri: str,
                        client_id: str) -> dict[str, Any]:
    if not jwks_uri.startswith("https://"):
        raise ValueError("JWKS URI must use HTTPS")
    if jwks_uri != f"{issuer}/.well-known/jwks.json":
        raise ValueError("JWKS URI does not match the trusted issuer")
    jwks = fetch_json(jwks_uri)
    header = jwt.get_unverified_header(token)
    kid = header.get("kid")
    if not isinstance(kid, str) or header.get("alg") != "RS256":
        raise ValueError("Unexpected token signing header")
    candidates = [key for key in jwks.get("keys", []) if key.get("kid") == kid]
    if len(candidates) != 1:
        raise ValueError("Signing key was not uniquely found in trusted JWKS")
    signing_key = jwt.PyJWK.from_dict(candidates[0]).key
    claims = jwt.decode(
        token,
        signing_key,
        algorithms=["RS256"],
        issuer=issuer,
        options={"require": ["exp", "iat", "iss", "token_use", "client_id", "scope"]},
        leeway=0,
    )
    if claims.get("token_use") != "access":
        raise ValueError("Token is not an access token")
    if claims.get("client_id") != client_id:
        raise ValueError("Token belongs to a different App Client")
    scopes = claims.get("scope")
    if not isinstance(scopes, str):
        raise ValueError("Token scope claim is invalid")
    return claims


class LocalAPI(BaseHTTPRequestHandler):
    server_version = "LocalM2MExercise/1.0"
    sys_version = ""
    claims: dict[str, Any]

    def log_message(self, fmt: str, *args: Any) -> None:
        # Suppress default request logging, which could expose headers.
        return

    def send_json(self, status: int, payload: dict[str, Any]) -> None:
        encoded = json.dumps(payload, separators=(",", ":")).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(encoded)

    def do_GET(self) -> None:
        authorization = self.headers.get("Authorization", "")
        expected = getattr(self.server, "expected_token", "")
        if not secrets.compare_digest(authorization, f"Bearer {expected}"):
            self.send_json(401, {"error": "unauthorized"})
            return
        if self.path == "/status":
            scopes = set(self.claims["scope"].split())
            if STATUS_SCOPE not in scopes:
                self.send_json(403, {"error": "forbidden"})
                return
            self.send_json(200, STATUS_DATA)
            return
        if self.path == "/faq/search":
            scopes = set(self.claims["scope"].split())
            if SEARCH_SCOPE not in scopes:
                self.send_json(403, {"error": "forbidden"})
                return
            # Search is fictional and deliberately has no dataset or mutation.
            self.send_json(200, {"results": []})
            return
        self.send_json(404, {"error": "not_found"})


def call_local(url: str, token: str) -> int:
    request = urllib.request.Request(
        url, headers={"Authorization": f"Bearer {token}", "Accept": "application/json"}
    )
    try:
        with no_proxy_opener().open(request, timeout=5) as response:
            response.read()
            return response.status
    except urllib.error.HTTPError as error:
        # Read and discard body; never print response content.
        error.read()
        return error.code


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pool-id", required=True)
    parser.add_argument("--issuer-type", required=True, choices=("ORIGINAL", "UPDATED"))
    parser.add_argument("--client-id", required=True)
    parser.add_argument("--domain-host", required=True)
    parser.add_argument("--token-endpoint", required=True)
    parser.add_argument("--jwks-uri", required=True)
    args = parser.parse_args()

    if "\n" in args.client_id or not args.client_id:
        print("Configuration rejected.")
        return 2
    issuer = expected_issuer(REGION, args.pool_id, args.issuer_type)
    discovery = fetch_json(f"{issuer}/.well-known/openid-configuration")
    # Derive and compare from trusted issuer Discovery. Never infer issuer from
    # the Cognito prefix domain hostname.
    if discovery.get("issuer") != issuer:
        raise ValueError("Discovery issuer does not match the expected issuer")
    if discovery.get("jwks_uri") != f"{issuer}/.well-known/jwks.json":
        raise ValueError("Discovery JWKS URI does not match the expected issuer")
    if discovery.get("token_endpoint") != args.token_endpoint:
        raise ValueError("Token endpoint does not match trusted Discovery")
    expected_token_endpoint = f"https://{args.domain_host}/oauth2/token"
    if args.token_endpoint != expected_token_endpoint:
        raise ValueError("Token endpoint does not match the dedicated prefix domain")
    parsed = urllib.parse.urlparse(args.token_endpoint)
    if (parsed.scheme != "https" or parsed.hostname != args.domain_host
            or parsed.username or parsed.password):
        raise ValueError("Token endpoint must be a plain HTTPS URL")

    if sys.stdin.isatty():
        secret = getpass.getpass("App Client secret (input hidden): ")
    else:
        secret = sys.stdin.readline().rstrip("\r\n")
    if not secret:
        print("Secret input is empty.")
        return 2

    token = get_access_token(args.token_endpoint, args.client_id, secret)
    secret = ""  # Drop the local reference as soon as the token has been issued.
    claims = verify_access_token(token, issuer, args.jwks_uri, args.client_id)
    sub_equals_client_id = claims.get("sub") == claims.get("client_id")
    if not sub_equals_client_id:
        print("sub_equals_client_id=false")
        return 1

    handler = type("BoundLocalAPI", (LocalAPI,), {"claims": claims})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    server.expected_token = token
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_port}"
        status_code = call_local(f"{base}/status", token)
        faq_code = call_local(f"{base}/faq/search", token)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
        token = ""

    client_id_matches_configured = claims.get("client_id") == args.client_id
    print(f"token_signature_and_claims_valid=true")
    print(f"sub_equals_client_id={str(sub_equals_client_id).lower()}")
    print(f"client_id_matches_configured_app_client={str(client_id_matches_configured).lower()}")
    print(f"status_route_http={status_code}")
    print(f"faq_search_route_http={faq_code}")
    print("token_or_secret_printed=false")
    return 0 if status_code == 200 and faq_code == 403 else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, RuntimeError, urllib.error.URLError, jwt.PyJWTError) as exc:
        # Error text may include provider data in edge cases; emit only a generic status.
        print(f"Stopped safely: {type(exc).__name__}", file=sys.stderr)
        raise SystemExit(2)
