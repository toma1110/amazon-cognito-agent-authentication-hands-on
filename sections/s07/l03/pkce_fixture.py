"""Acquire tokens from the normal login of the disposable Cognito test user."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
from dataclasses import dataclass, field
from html.parser import HTMLParser
from http.cookiejar import CookieJar
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit
from urllib.request import (
    HTTPCookieProcessor,
    HTTPRedirectHandler,
    ProxyHandler,
    Request,
    build_opener,
)


class FixtureLoginError(RuntimeError):
    """A safe message describing the stage, without secret response data."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


@dataclass
class LoginForm:
    action: str
    method: str
    inputs: list[dict[str, str]] = field(default_factory=list)


class ClassicLoginParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.forms: list[LoginForm] = []
        self.form: LoginForm | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        fields = {key: value or "" for key, value in attrs}
        if tag == "form":
            self.form = LoginForm(fields.get("action", ""), fields.get("method", "get"))
        elif tag == "input" and self.form is not None:
            self.form.inputs.append(fields)

    def handle_endtag(self, tag: str) -> None:
        if tag == "form" and self.form is not None:
            self.forms.append(self.form)
            self.form = None


def obtain_fixture_tokens(
    *,
    domain_host: str,
    client_id: str,
    username: str,
    password: str,
    scope: str,
    redirect_uri: str = "http://localhost:8765/callback",
) -> dict[str, str]:
    """Return only the Access and ID tokens; do not log or serialize them."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*\.auth\.ap-northeast-1\.amazoncognito\.com", domain_host):
        raise FixtureLoginError("Expected the dedicated Tokyo Cognito prefix domain")
    if redirect_uri != "http://localhost:8765/callback":
        raise FixtureLoginError("Expected the registered loopback callback")
    if not re.fullmatch(r"[A-Za-z0-9]+", client_id) or not username or not password:
        raise FixtureLoginError("Fixture configuration is incomplete")

    origin = f"https://{domain_host}"
    opener = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()), NoRedirect())

    def domain_path(url: str, paths: set[str]) -> bool:
        parsed = urlsplit(url)
        return (
            parsed.scheme == "https"
            and parsed.netloc == domain_host
            and parsed.path in paths
            and not parsed.fragment
        )

    def request(url: str, stage: str, data: dict | list[tuple[str, str]] | None = None):
        headers = {"User-Agent": "Cognito-S07-educational-fixture/1.0"}
        encoded = urlencode(data).encode("utf-8") if data is not None else None
        if encoded is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        if stage == "login":
            headers["Origin"] = origin
        try:
            with opener.open(Request(url, data=encoded, headers=headers), timeout=20) as response:
                return response.status, response.headers, response.read(512 * 1024)
        except HTTPError as error:
            with error:
                if error.code not in {301, 302, 303, 307, 308}:
                    raise FixtureLoginError(f"{stage} returned HTTP {error.code}") from None
                return error.code, error.headers, b""
        except (TimeoutError, URLError):
            raise FixtureLoginError(f"{stage} request did not complete") from None

    verifier = secrets.token_urlsafe(48)
    state = secrets.token_urlsafe(24)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": scope,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    current = f"{origin}/oauth2/authorize?{urlencode(params)}"
    candidates: list[tuple[str, list[tuple[str, str]]]] = []
    for _ in range(6):
        if not domain_path(current, {"/oauth2/authorize", "/login"}):
            raise FixtureLoginError("Authorization redirected outside the configured Cognito login")
        status, headers, body = request(current, "authorize")
        if status in {301, 302, 303, 307, 308}:
            current = urljoin(current, headers.get("Location", ""))
            continue
        if status != 200:
            raise FixtureLoginError("Authorization did not return a normal login form")
        parser = ClassicLoginParser()
        parser.feed(body.decode("utf-8"))
        for form in parser.forms:
            action = urljoin(current, form.action)
            names = {item.get("name") for item in form.inputs}
            if (
                form.method.lower() != "post"
                or not domain_path(action, {"/login"})
                or not {"username", "password"}.issubset(names)
            ):
                continue
            hidden = [
                (item["name"], item.get("value", ""))
                for item in form.inputs
                if item.get("type", "").lower() == "hidden"
                and item.get("name")
                and item["name"] not in {"username", "password"}
            ]
            if any(name.lower() in {"csrf", "_csrf"} and value for name, value in hidden):
                candidates.append((action, hidden))
        break

    if len({action for action, _ in candidates}) != 1:
        raise FixtureLoginError("Expected a Classic login form on the exact Cognito domain")
    action, fields = candidates[0]
    fields.extend([("username", username), ("password", password)])
    status, headers, _ = request(action, "login", fields)
    if status not in {301, 302, 303}:
        raise FixtureLoginError("Fixture login did not return the expected authorization redirect")

    callback = urlsplit(urljoin(action, headers.get("Location", "")))
    registered = urlsplit(redirect_uri)
    if (callback.scheme, callback.netloc, callback.path, callback.fragment) != (
        registered.scheme, registered.netloc, registered.path, ""
    ):
        raise FixtureLoginError("Fixture login did not return to the registered loopback callback")
    values = parse_qs(callback.query)
    codes = values.get("code", [])
    returned_state = values.get("state", [])
    if (
        values.get("error")
        or len(codes) != 1
        or len(returned_state) != 1
        or not hmac.compare_digest(returned_state[0], state)
    ):
        raise FixtureLoginError("Missing authorization code or invalid state")
    status, _, body = request(
        f"{origin}/oauth2/token",
        "token exchange",
        {
            "grant_type": "authorization_code",
            "code": codes[0],
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "code_verifier": verifier,
        },
    )
    if status != 200:
        raise FixtureLoginError("Authorization code exchange did not succeed")
    try:
        tokens = json.loads(body)
        access = tokens["access_token"]
        identity = tokens["id_token"]
    except (KeyError, TypeError, ValueError):
        raise FixtureLoginError("Expected both Access and ID tokens for the fixture") from None
    if not isinstance(access, str) or not isinstance(identity, str) or not access or not identity:
        raise FixtureLoginError("Fixture token response was incomplete")
    return {"access_token": access, "id_token": identity}
