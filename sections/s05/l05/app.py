"""Loopback-only Cognito PKCE client and read-only synthetic FAQ API."""

from __future__ import annotations

import argparse
import base64
import hmac
import hashlib
import http.cookies
import json
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener, urlopen

import jwt
from jwt import PyJWKClient

FAQ = (
    {"id": "hours", "question": "社内窓口の受付時間は？", "answer": "平日 9:00〜17:00（架空の案内）"},
    {"id": "vpn", "question": "VPNに接続できないときは？", "answer": "端末を再起動し、学習用窓口へ相談します（架空の案内）。"},
)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class State:
    def __init__(self, issuer: str, domain: str, client_id: str, callback: str):
        self.issuer, self.domain, self.client_id, self.callback = issuer, domain, client_id, callback
        discovery_url = f"{issuer}/.well-known/openid-configuration"
        with urlopen(discovery_url, timeout=15) as response:
            discovery = json.loads(response.read())
        expected_authorize = f"https://{domain}/oauth2/authorize"
        expected_token = f"https://{domain}/oauth2/token"
        expected_jwks = f"{issuer}/.well-known/jwks.json"
        if (discovery.get("issuer") != issuer or discovery.get("authorization_endpoint") != expected_authorize
                or discovery.get("token_endpoint") != expected_token or discovery.get("jwks_uri") != expected_jwks):
            raise ValueError("OIDC discovery did not match the configured issuer and Cognito prefix domain.")
        self.authorization_endpoint = discovery["authorization_endpoint"]
        self.token_endpoint = discovery["token_endpoint"]
        self.jwks_uri = discovery["jwks_uri"]
        self.direct_opener = build_opener(ProxyHandler({}), NoRedirect())
        self.lock = threading.Lock()
        self.flows: dict[str, dict] = {}
        self.sessions: dict[str, dict] = {}
        self.jwks = PyJWKClient(self.jwks_uri, cache_keys=True, timeout=10)

    def start(self, scope: str) -> str:
        state = secrets.token_urlsafe(32)
        nonce = secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(64)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
        with self.lock:
            self.flows = {key: value for key, value in self.flows.items() if time.time() - value["created"] <= 600}
            self.flows[state] = {"nonce": nonce, "verifier": verifier, "scope": scope, "created": time.time()}
        params = {
            "client_id": self.client_id, "response_type": "code", "scope": scope,
            "redirect_uri": self.callback, "state": state, "nonce": nonce,
            "code_challenge_method": "S256", "code_challenge": challenge,
        }
        return f"{self.authorization_endpoint}?{urlencode(params)}"

    def exchange(self, code: str, flow: dict) -> dict:
        body = urlencode({
            "grant_type": "authorization_code", "client_id": self.client_id,
            "code": code, "redirect_uri": self.callback, "code_verifier": flow["verifier"],
        }).encode("ascii")
        request = Request(self.token_endpoint, data=body, headers={"Content-Type": "application/x-www-form-urlencoded"})
        with self.direct_opener.open(request, timeout=15) as response:
            payload = json.loads(response.read())
        # Validate the ID token against the trusted issuer/JWKS and this flow's nonce.
        id_claims = self.validate_signature(payload["id_token"])
        if id_claims.get("token_use") != "id" or id_claims.get("aud") != self.client_id or id_claims.get("nonce") != flow["nonce"]:
            raise ValueError("ID token claims did not match this sign-in.")
        return {"access": payload["access_token"], "id": payload["id_token"], "scope": flow["scope"]}

    def validate_signature(self, token: str) -> dict:
        signing_key = self.jwks.get_signing_key_from_jwt(token)
        return jwt.decode(token, signing_key.key, algorithms=["RS256"], issuer=self.issuer,
                          options={"verify_aud": False, "require": ["exp", "iss"]}, leeway=0)


PAGE = r"""<!doctype html><meta charset=utf-8><title>FAQ API exercise</title>
<main><h1>架空FAQ API</h1><p>ログイン後、実行する確認を選びます。トークン値は画面に表示しません。</p>
<p><a href=/signin?mode=search>FAQ検索Scopeでサインイン</a></p>
<p><a href=/signin?mode=openid>openidのみでサインイン（Scope不足を確認）</a></p>
<section id=controls hidden><p id=status></p>
<label>検索するFAQ <select id=topic><option value=hours>受付時間</option><option value=vpn>VPN</option></select></label>
<button data-kind=access>アクセストークンでFAQ検索</button>
<button data-kind=id>IDトークンでFAQ検索</button>
<button data-kind=noscope>ScopeなしアクセストークンでFAQ検索</button>
<pre id=result></pre></section></main>
<script>
fetch('/session').then(r=>r.json()).then(s=>{if(s.ready){document.querySelector('#controls').hidden=false;document.querySelector('#status').textContent='サインイン済み。各ボタンはAPIの結果だけを表示します。';}});
document.querySelectorAll('button').forEach(b=>b.onclick=async()=>{let p=new URLSearchParams({case:b.dataset.kind,topic:document.querySelector('#topic').value});let r=await fetch('/api/faq?'+p);let d=await r.json();document.querySelector('#result').textContent='HTTP '+r.status+'\n'+JSON.stringify(d,null,2);});
</script>"""


def main() -> None:
    parser = argparse.ArgumentParser(description="Loopback Cognito PKCE demo with a synthetic read-only FAQ API")
    parser.add_argument("--issuer", required=True, help="Exact OIDC issuer URL, not the hosted UI domain")
    parser.add_argument("--domain", required=True, help="Exact Cognito prefix hostname, without scheme or path")
    parser.add_argument("--client-id", required=True)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    callback = f"http://localhost:{args.port}/callback"
    domain = args.domain.lower()
    issuer_pattern = r"https://(?:cognito-idp|issuer-cognito-idp)\.ap-northeast-1\.amazonaws\.com/ap-northeast-1_[A-Za-z0-9]+"
    domain_suffix = ".auth.ap-northeast-1.amazoncognito.com"
    prefix = domain[:-len(domain_suffix)] if domain.endswith(domain_suffix) else ""
    if (not re.fullmatch(issuer_pattern, args.issuer) or not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", prefix)):
        parser.error("issuer must be HTTPS without a trailing slash; domain must be a Tokyo Cognito prefix hostname")
    try:
        state = State(args.issuer, domain, args.client_id, callback)
    except (HTTPError, URLError, TimeoutError, ValueError, KeyError, json.JSONDecodeError):
        parser.error("OIDC Discovery could not be confirmed for this issuer and HTTPS Cognito domain")

    class Handler(BaseHTTPRequestHandler):
        server_version = "FAQExercise"
        sys_version = ""

        def log_message(self, *_args):
            # Default HTTP logs include request paths and query strings. Keep this silent.
            return

        def send_json(self, status: int, data: dict, cookie: str | None = None) -> None:
            raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(raw)))
            if cookie:
                self.send_header("Set-Cookie", cookie)
            self.end_headers()
            self.wfile.write(raw)

        def safe_host(self) -> bool:
            return self.headers.get("Host", "").lower() in {f"localhost:{args.port}", f"127.0.0.1:{args.port}"}

        def do_GET(self):
            if not self.safe_host():
                self.send_json(400, {"error": "invalid_host"})
                return
            parsed = urlparse(self.path)
            query = parse_qs(parsed.query)
            if parsed.path == "/":
                raw = PAGE.encode("utf-8")
                self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw))); self.send_header("Cache-Control", "no-store")
                self.end_headers(); self.wfile.write(raw)
            elif parsed.path == "/signin":
                mode = query.get("mode", [""])[0]
                scope = "openid faq/search" if mode == "search" else "openid" if mode == "openid" else ""
                if not scope:
                    self.send_json(400, {"error": "choose_search_or_openid"}); return
                auth_url = state.start(scope)
                flow_state = parse_qs(urlparse(auth_url).query)["state"][0]
                self.send_response(302); self.send_header("Location", auth_url); self.send_header("Cache-Control", "no-store")
                self.send_header("Set-Cookie", f"faq_oauth_state={flow_state}; HttpOnly; SameSite=Lax; Path=/callback; Max-Age=600"); self.end_headers()
            elif parsed.path == "/callback":
                oauth_error = query.get("error", [None])[0]
                code = query.get("code", [None])[0]
                flow_state = query.get("state", [None])[0]
                cookie = http.cookies.SimpleCookie()
                try: cookie.load(self.headers.get("Cookie", ""))
                except http.cookies.CookieError: cookie = http.cookies.SimpleCookie()
                state_cookie = cookie.get("faq_oauth_state")
                try:
                    valid_state = (bool(re.fullmatch(r"[A-Za-z0-9_-]{43}", flow_state or ""))
                                   and bool(state_cookie)
                                   and hmac.compare_digest(flow_state.encode("ascii"), state_cookie.value.encode("ascii")))
                except UnicodeEncodeError:
                    valid_state = False
                if not valid_state:
                    flow_state = None
                with state.lock:
                    flow = state.flows.pop(flow_state, None) if flow_state else None
                if oauth_error or not flow or time.time() - flow["created"] > 600 or not code:
                    self.send_json(400, {"error": "sign_in_failed_or_state_invalid"},
                                   "faq_oauth_state=; HttpOnly; SameSite=Lax; Path=/callback; Max-Age=0"); return
                try:
                    tokens = state.exchange(code, flow)
                    session_id = secrets.token_urlsafe(32)
                    with state.lock: state.sessions[session_id] = tokens
                    self.send_response(302); self.send_header("Location", "/"); self.send_header("Cache-Control", "no-store")
                    self.send_header("Set-Cookie", "faq_oauth_state=; HttpOnly; SameSite=Lax; Path=/callback; Max-Age=0")
                    self.send_header("Set-Cookie", f"faq_session={session_id}; HttpOnly; SameSite=Lax; Path=/; Max-Age=3600")
                    self.end_headers()
                except (HTTPError, URLError, KeyError, ValueError, jwt.PyJWTError, TimeoutError):
                    self.send_json(502, {"error": "token_exchange_or_validation_failed"})
            elif parsed.path == "/session":
                sid = self.session_id()
                with state.lock: ready = bool(sid and sid in state.sessions)
                self.send_json(200, {"ready": ready})
            elif parsed.path == "/api/faq":
                self.api(query.get("case", [""])[0])
            elif parsed.path == "/api/verify":
                self.verify_bearer(query.get("topic", [""])[0])
            else:
                self.send_json(404, {"error": "not_found"})

        def session_id(self) -> str | None:
            cookie = http.cookies.SimpleCookie()
            try: cookie.load(self.headers.get("Cookie", ""))
            except http.cookies.CookieError: return None
            morsel = cookie.get("faq_session")
            return morsel.value if morsel else None

        def api(self, case: str) -> None:
            sid = self.session_id()
            with state.lock: tokens = state.sessions.get(sid) if sid else None
            if not tokens:
                self.send_json(401, {"error": "sign_in_required"}); return
            token = tokens.get("id") if case == "id" else tokens.get("access")
            if case == "noscope":
                # Only an access token obtained via the separate openid-only flow qualifies.
                token = tokens.get("access") if tokens.get("scope") == "openid" else None
                if not token:
                    self.send_json(409, {"error": "sign_in_with_openid_only_first"}); return
            if case not in {"access", "id", "noscope"}:
                self.send_json(400, {"error": "unknown_case"}); return
            topic = parse_qs(urlparse(self.path).query).get("topic", [""])[0]
            if topic not in {item["id"] for item in FAQ}:
                self.send_json(400, {"error": "choose_an_exact_FAQ_topic"}); return
            # The browser never receives a token. This adapter sends it only as a
            # server-to-server Bearer header to the separate verifier route.
            request = Request(f"http://127.0.0.1:{args.port}/api/verify?{urlencode({'topic': topic})}",
                              headers={"Authorization": f"Bearer {token}"})
            try:
                with state.direct_opener.open(request, timeout=10) as response:
                    result = json.loads(response.read())
                    self.send_json(response.status, result)
            except HTTPError as error:
                try: result = json.loads(error.read())
                except (ValueError, json.JSONDecodeError): result = {"error": "request_rejected"}
                self.send_json(error.code, result)
            except (URLError, TimeoutError, OSError, ValueError):
                self.send_json(502, {"error": "local_verifier_unavailable"})

        def verify_bearer(self, topic: str) -> None:
            authorization = self.headers.get("Authorization", "")
            if not authorization.startswith("Bearer ") or len(authorization) <= 7:
                self.send_json(401, {"error": "bearer_token_required"}); return
            token = authorization[7:]
            try:
                claims = state.validate_signature(token)
            except (jwt.PyJWTError, ValueError, URLError, TimeoutError):
                self.send_json(401, {"error": "invalid_token"}); return
            # Establish trusted issuer/signature/expiry first, then token type and client, then scope.
            if claims.get("iss") != state.issuer or claims.get("token_use") != "access":
                self.send_json(401, {"error": "access_token_required"}); return
            if claims.get("client_id") != state.client_id:
                self.send_json(401, {"error": "wrong_app_client"}); return
            scopes = set(str(claims.get("scope", "")).split())
            if "faq/search" not in scopes:
                self.send_json(403, {"error": "required_scope_missing"}); return
            matches = [item for item in FAQ if item["id"] == topic]
            if not matches:
                self.send_json(400, {"error": "choose_an_exact_FAQ_topic"}); return
            self.send_json(200, {"items": matches})

        def do_POST(self):
            self.send_json(405, {"error": "read_only_api"})

    class QuietServer(ThreadingHTTPServer):
        def handle_error(self, _request, _client_address):
            # Avoid the standard traceback, which can include a callback URL.
            return

    server = QuietServer(("127.0.0.1", args.port), Handler)
    server.daemon_threads = True
    print(f"Listening on http://localhost:{args.port}/ (Ctrl+C to stop). No token values are printed.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
