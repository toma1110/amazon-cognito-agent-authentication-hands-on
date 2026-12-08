"""Bounded S09 checks against one dedicated, already provisioned S07 fixture.

This runner is intentionally supplemental. It never provisions the S07 stack,
never reads or prints token/secret values, and never uses a non-fixture target.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import importlib
import json
import os
import re
import stat
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit


REGION = "ap-northeast-1"
S07_PREFIX = "u5-cog-s07-l03-i601-"
PINNED_COMMIT = "947cbc7ffed6cdd91a3a519fc7db5b33443b12b5"
TOOL_NAME = "updates___get_status"
TOOL_ARGS = {"record_id": "S07-DEMO"}
MACHINE_SCOPE = "faq/status.read"
USER_SCOPE = "faq/agent.invoke"
MAX_WAIT_SECONDS = 360
EXPIRY_GRACE_SECONDS = 45
_NO_REDIRECT: Any = None

# Git blob object IDs from the accepted S07 commit. Checking the imported code
# prevents accidental use of a modified working copy as the teaching fixture.
PINNED_BLOBS = {
    "README.md": "f328e539228dc6ec43b23f7f7b6c380c68b971e1",
    "bootstrap.py": "2e2280f6389a2fb3d026ca8fc192e4dfb3079a3a",
    "cleanup.py": "09d3c9b00ccbabb54369d3a18303e92eb093df76",
    "integrated_agentcore.py": "1daa719bc234cbe244bc324a33d335a56a333937",
    "integrated_lifecycle.py": "f84986e629be3352713883431b05d2c3406f31de",
    "integrated_runner.py": "dd1625a22c3a4883e63a0074239412019a5cf525",
    "main.py": "86a417f343cf2dde93bfa3d1ca1ac62571389a41",
    "package_runtime.py": "bd6565f4adb0fe64c8d25ff456c764cae398ceb3",
    "pkce_fixture.py": "cfd96ea429075de76c5016e15595d2c9cc8e92b2",
    "probes.py": "506f3fe818a67f2b9ca8dd7cc01fb5ea05a849b3",
    "requirements.txt": "c79072e1c8ae03c42a1941ee290dd7c6103e9036",
    "runtime-deps.lock": "16cf63ab90ded3187f8c1890118b362c688e9240",
}


class SafeStop(RuntimeError):
    """A fail-closed error with no credential-bearing service response."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


def _utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _emit(case: str, observation: str, **fields: Any) -> None:
    record = {"time_utc": _utc(), "case": case, "observation": observation, **fields}
    print(json.dumps(record, sort_keys=True, separators=(",", ":")), flush=True)


def _check_private_dir(path: Path, required_parent: Path, prefix: str) -> Path:
    if path.is_symlink():
        raise SafeStop("The supplied work directory cannot be a symbolic link.")
    resolved = path.resolve(strict=True)
    st = resolved.stat()
    if (resolved.parent != required_parent.resolve(strict=True)
            or not resolved.name.startswith(prefix)
            or not stat.S_ISDIR(st.st_mode)
            or st.st_uid != os.getuid()
            or st.st_mode & 0o077):
        raise SafeStop("The supplied work directory is not the exact owned private fixture directory.")
    return resolved


def _check_private_file(path: Path) -> None:
    st = path.lstat()
    if (not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077):
        raise SafeStop("A fixture state or result file is not a private regular file; preserve it for review.")


def _git_blob_id(path: Path) -> str:
    data = path.read_bytes()
    header = f"blob {len(data)}\0".encode("ascii")
    return hashlib.sha1(header + data).hexdigest()


def _load_fixed_s07(path: Path):
    global _NO_REDIRECT
    source = path.resolve(strict=True)
    if not source.is_dir():
        raise SafeStop("--s07-dir must name the fixed S07 L03 package directory.")
    for name, expected in PINNED_BLOBS.items():
        candidate = source / name
        if candidate.is_symlink() or not candidate.is_file() or _git_blob_id(candidate) != expected:
            raise SafeStop("The supplied S07 files do not match the accepted fixed commit.")
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(source))
    runner = importlib.import_module("integrated_runner")
    pkce = importlib.import_module("pkce_fixture")
    probes = importlib.import_module("probes")
    lifecycle = importlib.import_module("integrated_lifecycle")
    agentcore = importlib.import_module("integrated_agentcore")
    _NO_REDIRECT = pkce.NoRedirect
    return source, runner, pkce, probes, lifecycle, agentcore


@contextmanager
def _run_lock(work: Path):
    """Prevent overlapping case phases; an interrupted lock requires inspection."""
    path = work / "s09.lock"
    payload = f"pid={os.getpid()} started={_utc()}\n"
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise SafeStop("Another S09 phase is active or left an interrupted lock; inspect before continuing.") from None
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        yield
    finally:
        try:
            if path.is_file() and not path.is_symlink() and path.read_text(encoding="utf-8") == payload:
                path.unlink()
        except OSError:
            pass


def _read_json_private(path: Path) -> dict[str, Any]:
    if path.is_symlink() or not path.is_file():
        raise SafeStop("Private S07 state is missing or not a regular file; do not infer fixture resources.")
    _check_private_file(path)
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise SafeStop("Private S07 state could not be read safely; preserve it for review.") from None
    if not isinstance(value, dict):
        raise SafeStop("Private S07 state has an unexpected shape; preserve it for review.")
    return value


def _write_json_private(path: Path, value: dict[str, Any]) -> None:
    pending = path.with_name(path.name + ".pending")
    if pending.exists() or pending.is_symlink():
        raise SafeStop("A pending supplemental state file exists; inspect it before continuing.")
    fd = os.open(pending, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(value, stream, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(pending, path)
    except Exception:
        try:
            pending.unlink()
        except OSError:
            pass
        raise


def _load_supplemental_state(path: Path, base: dict[str, Any]) -> dict[str, Any]:
    if not path.exists():
        state = {"region": REGION, "account": base["account"], "prefix": base["prefix"],
                 "cases": {}, "created_client_id": None, "created_client_name": None}
        _write_json_private(path, state)
        return state
    state = _read_json_private(path)
    if (state.get("region") != REGION or state.get("account") != base["account"]
            or state.get("prefix") != base["prefix"] or not isinstance(state.get("cases"), dict)):
        raise SafeStop("Supplemental state does not belong to this exact S07 fixture; preserve both states.")
    return state


def _start_case(state: dict[str, Any], state_path: Path, name: str) -> None:
    row = state["cases"].get(name)
    if isinstance(row, dict) and row.get("status") == "complete":
        raise SafeStop(f"Case {name} is already complete; read its safe result instead of repeating it.")
    if isinstance(row, dict) and row.get("status") == "started":
        raise SafeStop(f"Case {name} was interrupted; inspect live fixture state before resuming.")
    state["cases"][name] = {"status": "started", "started_utc": _utc()}
    _write_json_private(state_path, state)


def _finish_case(state: dict[str, Any], state_path: Path, name: str) -> None:
    state["cases"][name]["status"] = "complete"
    state["cases"][name]["completed_utc"] = _utc()
    _write_json_private(state_path, state)


def _verify_fixture(session: Any, base: dict[str, Any], runner: Any, work: Path) -> None:
    runner._validate_saved(base, base["account"])
    if base.get("region") != REGION:
        raise SafeStop("The S07 state is not Tokyo; stop before any request.")
    if (base.get("domain_prefix") != base.get("prefix")
            or base.get("domain_host") != f"{base.get('prefix')}.auth.{REGION}.amazoncognito.com"
            or base.get("issuer_url") != f"https://cognito-idp.{REGION}.amazonaws.com/{base.get('pool_id')}"):
        raise SafeStop("S07's saved issuer or domain host does not match its exact naming contract.")
    cognito = session.client("cognito-idp", region_name=REGION)
    pool = cognito.describe_user_pool(UserPoolId=base["pool_id"])["UserPool"]
    tags = pool.get("UserPoolTags", {})
    if (pool.get("Name") != base.get("pool_name") or pool.get("UserPoolTier") != "LITE"
            or pool.get("IssuerConfiguration", {}).get("Type") != "ORIGINAL"
            or tags.get("Purpose") != "udemy5-i601" or tags.get("RunTag") != base.get("tag")):
        raise SafeStop("Cognito Pool readback did not match the exact S07 Lite fixture.")
    domain = cognito.describe_user_pool_domain(Domain=base["domain_prefix"]).get("DomainDescription", {})
    if domain.get("Status") != "ACTIVE" or domain.get("UserPoolId") != base["pool_id"]:
        raise SafeStop("The exact Cognito domain is not ACTIVE for the dedicated S07 Pool.")
    resources = cognito.describe_resource_server(UserPoolId=base["pool_id"], Identifier="faq")["ResourceServer"]
    scopes = {f"faq/{scope.get('ScopeName')}" for scope in resources.get("Scopes", [])}
    if scopes != {USER_SCOPE, MACHINE_SCOPE}:
        raise SafeStop("The fixture Resource Server scopes differ from the fixed S07 package.")
    user = cognito.describe_user_pool_client(UserPoolId=base["pool_id"], ClientId=base["user_client_id"])["UserPoolClient"]
    if (user.get("ClientName") != base.get("user_client_name") or user.get("ClientSecret")
            or user.get("AllowedOAuthFlows") != ["code"]
            or set(user.get("AllowedOAuthScopes", [])) != {"openid", USER_SCOPE}
            or user.get("CallbackURLs") != ["http://localhost:8765/callback"]):
        raise SafeStop("The original S07 user client readback did not match its PKCE fixture.")
    machine = cognito.describe_user_pool_client(UserPoolId=base["pool_id"], ClientId=base["machine_client_id"])["UserPoolClient"]
    if (machine.get("ClientName") != base.get("machine_client_name")
            or not isinstance(machine.get("ClientSecret"), str) or not machine["ClientSecret"]
            or machine.get("AllowedOAuthFlows") != ["client_credentials"]
            or set(machine.get("AllowedOAuthScopes", [])) != {MACHINE_SCOPE}):
        raise SafeStop("The original S07 M2M client readback did not match its exact fixture.")
    # Run S07's own exact Runtime, Gateway, Lambda and IAM readbacks.
    runner._pretest_readback(session, base)


def _request_id(headers: Any) -> str | None:
    value = headers.get("x-amzn-requestid") or headers.get("x-amz-request-id")
    if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9-]{12,80}", value):
        return value
    return None


def _token_endpoint_request(url: str, expected_host: str, body: dict[str, str],
                            authorization: str | None = None) -> dict[str, Any]:
    status, request_id, token, error_category = _post_token(url, expected_host, body, authorization)
    if token is not None:
        del token
    return {"http_status": status, "request_id": request_id,
            "oauth_error_category": error_category}


def _post_token(url: str, expected_host: str, body: dict[str, str],
                authorization: str | None = None) -> tuple[int, str | None, str | None, str | None]:
    try:
        _validate_https_fixture_endpoint(url, expected_host, "/oauth2/token")
    except ValueError:
        raise SafeStop("The token endpoint must be the exact credential-free HTTPS fixture endpoint.") from None
    headers = {"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"}
    if authorization is not None:
        headers["Authorization"] = authorization
    request = urllib.request.Request(url, data=urllib.parse.urlencode(body).encode("ascii"), headers=headers, method="POST")
    if _NO_REDIRECT is None:
        raise SafeStop("Pinned S07 redirect protection was not loaded.")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NO_REDIRECT())
    payload: Any = None
    error_category: str | None = None
    try:
        with opener.open(request, timeout=15) as response:
            status = response.status
            request_id = _request_id(response.headers)
            raw = response.read(256 * 1024 + 1)
            if len(raw) > 256 * 1024:
                raise SafeStop("Token endpoint response exceeded the bounded size.")
            if status == 200:
                payload = json.loads(raw.decode("utf-8"))
    except urllib.error.HTTPError as exc:
        status = exc.code
        request_id = _request_id(exc.headers)
        raw = exc.read(4096)
        exc.close()
        payload = None
        try:
            parsed = json.loads(raw.decode("utf-8"))
            error = parsed.get("error") if isinstance(parsed, dict) else None
            allowed_errors = {"invalid_client", "invalid_scope", "unauthorized_client"}
            error_category = error if isinstance(error, str) and error in allowed_errors else "other_error"
        except (UnicodeDecodeError, json.JSONDecodeError, AttributeError):
            error_category = "unclassified_error"
    except (TimeoutError, urllib.error.URLError, OSError):
        raise SafeStop("Token endpoint request failed without a safe HTTP response; stop and inspect state.") from None
    token = payload.get("access_token") if isinstance(payload, dict) else None
    if status == 200 and (not isinstance(token, str) or not token):
        raise SafeStop("Token endpoint returned success without a usable access token.")
    return status, request_id, token, error_category


def _client_credentials_token(session: Any, base: dict[str, Any], client_id: str,
                              client_name: str) -> tuple[str, dict[str, Any]]:
    client = session.client("cognito-idp", region_name=REGION).describe_user_pool_client(
        UserPoolId=base["pool_id"], ClientId=client_id
    )["UserPoolClient"]
    secret = client.get("ClientSecret")
    if (client.get("ClientName") != client_name or not isinstance(secret, str) or not secret
            or client.get("AllowedOAuthFlows") != ["client_credentials"]
            or set(client.get("AllowedOAuthScopes", [])) != {MACHINE_SCOPE}):
        raise SafeStop("The selected dedicated M2M client does not match the exact expected configuration.")
    basic = base64.b64encode(f"{client_id}:{secret}".encode("utf-8")).decode("ascii")
    del secret
    status, request_id, token, error_category = _post_token(
        f"https://{base['domain_host']}/oauth2/token", base["domain_host"],
        {"grant_type": "client_credentials", "client_id": client_id, "scope": MACHINE_SCOPE},
        f"Basic {basic}",
    )
    del basic
    if status != 200 or token is None:
        raise SafeStop("The dedicated M2M client did not obtain a token.")
    return token, {"http_status": status, "request_id": request_id,
                   "oauth_error_category": error_category}


def _load_machine_secret(session: Any, base: dict[str, Any]) -> str:
    client = session.client("cognito-idp", region_name=REGION).describe_user_pool_client(
        UserPoolId=base["pool_id"], ClientId=base["machine_client_id"]
    )["UserPoolClient"]
    if (client.get("ClientName") != base.get("machine_client_name")
            or client.get("AllowedOAuthFlows") != ["client_credentials"]
            or set(client.get("AllowedOAuthScopes", [])) != {MACHINE_SCOPE}
            or not isinstance(client.get("ClientSecret"), str) or not client["ClientSecret"]):
        raise SafeStop("The exact S07 M2M client readback did not match the fixture.")
    return client["ClientSecret"]


def _gateway_summary(runner: Any, probes: Any, base: dict[str, Any], token: str,
                     args: dict[str, Any] = TOOL_ARGS) -> dict[str, Any]:
    response = probes.gateway_call(base["gateway_url"], token, TOOL_NAME, args)
    return runner._gateway_summary(response)


def _get_machine_token(runner: Any, session: Any, base: dict[str, Any]) -> str:
    return runner._machine_token(session, base)


def _case_l02(session: Any, base: dict[str, Any], runner: Any, state: dict[str, Any],
              state_path: Path) -> None:
    _start_case(state, state_path, "l02")
    secret = _load_machine_secret(session, base)
    basic = base64.b64encode(f"{base['machine_client_id']}:{secret}".encode("utf-8")).decode("ascii")
    del secret
    url = f"https://{base['domain_host']}/oauth2/token"
    common = {"grant_type": "client_credentials", "client_id": base["machine_client_id"]}

    # Scope contrast is already supported by Issue 600's accepted live run:
    # one status token produced local HTTP 200 for faq/status.read and HTTP 403
    # for faq/search. This case adds no duplicate scope token requests.
    _emit("l02", "scope_contrast_reused_from_issue_600", source="#600",
          status_scope_http=200, search_scope_http=403, new_scope_probe_sent=False)

    # First negative: omit HTTP Basic authentication entirely.
    missing_secret = _token_endpoint_request(url, base["domain_host"], {**common, "scope": MACHINE_SCOPE})
    _emit("l02", "cognito_missing_client_secret", **missing_secret)
    if missing_secret["http_status"] < 400:
        raise SafeStop("Cognito accepted the secretless client_credentials request; stop this case.")

    # Restore with the one exact owned secret and supported scope.
    valid_after_secret = _token_endpoint_request(url, base["domain_host"],
                                                {**common, "scope": MACHINE_SCOPE}, f"Basic {basic}")
    _emit("l02", "cognito_valid_secret_and_scope", **valid_after_secret)
    if valid_after_secret["http_status"] != 200:
        raise SafeStop("The exact M2M client did not recover after the secretless request.")

    del basic
    _finish_case(state, state_path, "l02")


def _read_only_user_tokens(session: Any, base: dict[str, Any], client_id: str, pkce: Any) -> dict[str, str]:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789!@#$%*-_"
    import secrets
    password = "Aa7!" + "".join(secrets.choice(alphabet) for _ in range(24))
    try:
        session.client("cognito-idp", region_name=REGION).admin_set_user_password(
            UserPoolId=base["pool_id"], Username=base["fixture_username"], Password=password, Permanent=True
        )
        return pkce.obtain_fixture_tokens(
            domain_host=base["domain_host"], client_id=client_id,
            username=base["fixture_username"], password=password,
            scope=f"openid {USER_SCOPE}",
        )
    finally:
        del password


def _safe_client_name(base: dict[str, Any]) -> str:
    suffix = base["prefix"].removeprefix(S07_PREFIX)
    if not re.fullmatch(r"[0-9a-f]{14}", suffix):
        raise SafeStop("The S07 fixture prefix did not match the exact naming contract.")
    return f"u5s09-alt-{suffix}"


def _get_or_create_alt_client(session: Any, base: dict[str, Any], state: dict[str, Any],
                              state_path: Path) -> tuple[str, str]:
    cognito = session.client("cognito-idp", region_name=REGION)
    expected_name = _safe_client_name(base)
    saved_id = state.get("created_client_id")
    if saved_id:
        existing = cognito.describe_user_pool_client(UserPoolId=base["pool_id"], ClientId=saved_id)["UserPoolClient"]
        if (existing.get("ClientName") != expected_name
                or existing.get("AllowedOAuthFlows") != ["client_credentials"]
        or set(existing.get("AllowedOAuthScopes", [])) != {MACHINE_SCOPE}):
            raise SafeStop("The saved alternate client no longer matches the exact dedicated plan.")
        if not isinstance(existing.get("ClientSecret"), str) or not existing["ClientSecret"]:
            raise SafeStop("Saved alternate M2M client has no readable secret; do not recreate it.")
        return saved_id, expected_name
    if state.get("created_client_name") == expected_name:
        raise SafeStop("Alternate-client creation was interrupted; inspect the Pool before any retry.")
    paged = cognito.get_paginator("list_user_pool_clients")
    matches = [item for page in paged.paginate(UserPoolId=base["pool_id"], MaxResults=60)
               for item in page.get("UserPoolClients", []) if item.get("ClientName") == expected_name]
    if matches:
        raise SafeStop("The exact alternate-client name already exists without saved ownership state.")

    # Intent is durably checkpointed before the one create request to prevent duplicates on resume.
    state["created_client_name"] = expected_name
    state["created_client_attempted"] = True
    _write_json_private(state_path, state)
    original = cognito.describe_user_pool_client(
        UserPoolId=base["pool_id"], ClientId=base["machine_client_id"]
    )["UserPoolClient"]
    if (original.get("ClientName") != base.get("machine_client_name")
            or not original.get("ClientSecret")
            or original.get("AllowedOAuthFlows") != ["client_credentials"]
            or set(original.get("AllowedOAuthScopes", [])) != {MACHINE_SCOPE}):
        raise SafeStop("The original S07 M2M client is not the expected Gateway fixture.")
    units = original.get("TokenValidityUnits", {})
    response = cognito.create_user_pool_client(
        UserPoolId=base["pool_id"], ClientName=expected_name, GenerateSecret=True,
        AllowedOAuthFlowsUserPoolClient=True, AllowedOAuthFlows=["client_credentials"],
        AllowedOAuthScopes=[MACHINE_SCOPE],
        SupportedIdentityProviders=["COGNITO"],
        PreventUserExistenceErrors=original.get("PreventUserExistenceErrors", "ENABLED"),
        EnableTokenRevocation=original.get("EnableTokenRevocation", True),
        AccessTokenValidity=original.get("AccessTokenValidity", 5),
        TokenValidityUnits=units,
    )
    created = response["UserPoolClient"]
    client_id = created["ClientId"]
    created.pop("ClientSecret", None)
    del created, response
    state["created_client_id"] = client_id
    state["created_client_name"] = expected_name
    _write_json_private(state_path, state)
    return client_id, expected_name


def _case_l03(session: Any, base: dict[str, Any], runner: Any, probes: Any,
              state: dict[str, Any], state_path: Path) -> None:
    _start_case(state, state_path, "l03")
    _verify_fixture(session, base, runner, Path(base["work_dir"]))
    alternate_id, alternate_name = _get_or_create_alt_client(session, base, state, state_path)
    gateway_response = session.client("bedrock-agentcore-control", region_name=REGION).get_gateway(
        gatewayIdentifier=base["gateway_id"]
    )
    gateway = gateway_response.get("gateway", gateway_response)
    auth = gateway.get("authorizerConfiguration", {})
    allowed = (auth.get("customJWTAuthorizer", {}).get("allowedClients")
               or auth.get("customJwtAuthorizer", {}).get("allowedClients") or [])
    if gateway.get("gatewayArn") != base.get("gateway_arn") or allowed != [base["machine_client_id"]]:
        raise SafeStop("Gateway allowedClients readback did not identify the exact single-client fixture.")
    alternate, alt_meta = _client_credentials_token(session, base, alternate_id, alternate_name)
    alt = _gateway_summary(runner, probes, base, alternate)
    del alternate
    _emit("l03", "same_pool_same_scope_different_client", http_status=alt.get("http_status"),
          mcp_is_error=alt.get("mcp_is_error"), fixture_marker_observed=alt.get("fixture_marker_observed") is True,
          valid_m2m_token_received=alt_meta["http_status"] == 200)
    if alt.get("http_status") not in {401, 403} or alt.get("fixture_marker_observed") is True:
        raise SafeStop("Gateway did not reject the token from the alternate allowedClients value.")
    original, original_meta = _client_credentials_token(
        session, base, base["machine_client_id"], base["machine_client_name"]
    )
    restored = _gateway_summary(runner, probes, base, original)
    del original
    _emit("l03", "original_allowed_client_restored", http_status=restored.get("http_status"),
          mcp_is_error=restored.get("mcp_is_error"), fixture_marker_observed=restored.get("fixture_marker_observed") is True,
          valid_m2m_token_received=original_meta["http_status"] == 200)
    if restored.get("http_status") != 200 or restored.get("mcp_is_error") is not False \
            or restored.get("fixture_marker_observed") is not True:
        raise SafeStop("The original allowed client did not pass after the alternate-client denial.")
    _finish_case(state, state_path, "l03")


def _validate_discovery_uri(value: str, issuer: str) -> None:
    expected = f"{issuer}/.well-known/openid-configuration"
    parts = urlsplit(value)
    if (value != expected or parts.scheme != "https" or parts.query or parts.fragment
            or parts.username or parts.password):
        raise ValueError("Discovery URL does not match the exact trusted HTTPS issuer.")


def _validate_https_fixture_endpoint(value: str, host: str, path: str) -> None:
    parts = urlsplit(value)
    if (parts.scheme != "https" or parts.hostname != host or parts.path != path
            or parts.username or parts.password or parts.query or parts.fragment):
        raise ValueError("Endpoint is not the exact credential-free HTTPS fixture URL.")


def _valid_discovery(document: dict[str, Any], issuer: str, domain_host: str) -> bool:
    if not isinstance(document, dict):
        return False
    expected = {
        "issuer": issuer,
        "authorization_endpoint": f"https://{domain_host}/oauth2/authorize",
        "token_endpoint": f"https://{domain_host}/oauth2/token",
        "jwks_uri": f"{issuer}/.well-known/jwks.json",
    }
    try:
        _validate_discovery_uri(f"{issuer}/.well-known/openid-configuration", issuer)
        _validate_https_fixture_endpoint(expected["token_endpoint"], domain_host, "/oauth2/token")
        _validate_https_fixture_endpoint(expected["authorization_endpoint"], domain_host, "/oauth2/authorize")
        _validate_https_fixture_endpoint(expected["jwks_uri"], urlsplit(issuer).hostname or "", urlsplit(issuer).path + "/.well-known/jwks.json")
    except ValueError:
        return False
    return all(document.get(key) == value for key, value in expected.items())


def _case_l04(base: dict[str, Any], state: dict[str, Any], state_path: Path) -> None:
    _start_case(state, state_path, "l04")
    issuer = base.get("issuer_url")
    domain = base.get("domain_host")
    issuer_parts, domain_parts = urlsplit(issuer or ""), urlsplit(f"https://{domain or ''}")
    if (issuer_parts.scheme != "https" or issuer_parts.query or issuer_parts.fragment
            or domain_parts.scheme != "https" or domain_parts.path):
        raise SafeStop("Fixture issuer or domain is not a bare HTTPS endpoint.")
    discovery_url = f"{issuer}/.well-known/openid-configuration"
    try:
        _validate_discovery_uri(discovery_url, issuer)
    except ValueError:
        raise SafeStop("Trusted Discovery URL failed the local HTTPS guard.") from None
    request = urllib.request.Request(discovery_url, headers={"Accept": "application/json"})
    if _NO_REDIRECT is None:
        raise SafeStop("Pinned S07 redirect protection was not loaded.")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NO_REDIRECT())
    try:
        with opener.open(request, timeout=15) as response:
            if response.status != 200:
                raise SafeStop("Trusted Discovery endpoint did not return HTTP 200.")
            document = json.loads(response.read(128 * 1024 + 1))
    except (TimeoutError, urllib.error.URLError, OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise SafeStop("Trusted Discovery response could not be read safely.") from None
    if len(json.dumps(document).encode("utf-8")) > 128 * 1024 or not _valid_discovery(document, issuer, domain):
        raise SafeStop("Live Discovery metadata did not match the S07 issuer and domain.")
    _emit("l04", "live_discovery_matches_exact_https_fixture", metadata_match=True)

    wrong_discovery_rejected = False
    try:
        _validate_discovery_uri(f"https://{domain}/wrong/.well-known/openid-configuration", issuer)
    except ValueError:
        wrong_discovery_rejected = True
    http_rejected = False
    try:
        _validate_https_fixture_endpoint(f"http://{domain}/oauth2/token", domain, "/oauth2/token")
    except ValueError:
        http_rejected = True
    _emit("l04", "local_preflight_rejections", wrong_discovery_rejected=wrong_discovery_rejected,
          http_token_endpoint_rejected=http_rejected, network_request_sent_for_invalid_cases=False,
          credentials_sent_for_invalid_cases=False)
    if not wrong_discovery_rejected or not http_rejected:
        raise SafeStop("A local invalid-endpoint preflight unexpectedly accepted its negative input.")
    _finish_case(state, state_path, "l04")


def _case_l05(session: Any, base: dict[str, Any], runner: Any,
              state: dict[str, Any], state_path: Path) -> None:
    _start_case(state, state_path, "l05")
    valid_url = runner._runtime_url(base)
    corrupted = dict(base)
    corrupted["runtime_id"] = base["runtime_arn"]
    arn_as_id_rejected = False
    try:
        runner._runtime_url(corrupted)
    except (ValueError, RuntimeError):
        arn_as_id_rejected = True
    if not arn_as_id_rejected or not valid_url.startswith(f"https://bedrock-agentcore.{REGION}.amazonaws.com/runtimes/"):
        raise SafeStop("Pinned local Runtime URL guard did not distinguish Runtime ID from ARN.")
    control = session.client("bedrock-agentcore-control", region_name=REGION)
    runtime = control.get_agent_runtime(agentRuntimeId=base["runtime_id"])
    if (runtime.get("agentRuntimeId") != base["runtime_id"]
            or runtime.get("agentRuntimeArn") != base["runtime_arn"]
            or runtime.get("status") != "READY"):
        raise SafeStop("Read-only Runtime lookup did not match the exact S07 ID and ARN.")
    _emit("l05", "runtime_identifier_guard_and_readback", local_guard_rejected_arn_as_id=True,
          aws_get_agent_runtime_by_id_matches_arn=True,
          invoke_url_uses_encoded_arn=True,
          wrong_identifier_request_sent=False)
    _finish_case(state, state_path, "l05")


def _role_tags_match(iam: Any, base: dict[str, Any]) -> bool:
    current = iam.get_role(RoleName=base["gateway_role"])["Role"]
    tags = {item.get("Key"): item.get("Value") for item in
            iam.list_role_tags(RoleName=base["gateway_role"]).get("Tags", [])}
    return (current.get("Arn") == base["gateway_role_arn"]
            and tags == {"Purpose": "udemy5-i601", "RunTag": base["tag"]})


def _read_gateway_policy(iam: Any, base: dict[str, Any]) -> dict[str, Any] | None:
    try:
        result = iam.get_role_policy(RoleName=base["gateway_role"], PolicyName=base["gateway_policy"])
    except iam.exceptions.NoSuchEntityException:
        return None
    doc = result.get("PolicyDocument")
    return doc if isinstance(doc, dict) else None


def _expected_gateway_policy(base: dict[str, Any]) -> dict[str, Any]:
    return {"Version": "2012-10-17", "Statement": [{
        "Effect": "Allow", "Action": "lambda:InvokeFunction", "Resource": base["lambda_arn"],
    }]}


def _verify_restore_context(session: Any, base: dict[str, Any], lifecycle: Any,
                           agentcore: Any, expected_policy: dict[str, Any]) -> None:
    """Read-only ownership and dependency checks before recovering IAM state."""
    if expected_policy != _expected_gateway_policy(base):
        raise SafeStop("Saved restore policy is not exactly the single dedicated Lambda permission.")
    control = session.client("bedrock-agentcore-control", region_name=REGION)
    iam = session.client("iam")
    runtime = control.get_agent_runtime(agentRuntimeId=base["runtime_id"])
    identity = (runtime.get("workloadIdentityDetails") or {}).get("workloadIdentityArn")
    if (runtime.get("status") != "READY"
            or runtime.get("agentRuntimeArn") != base["runtime_arn"]
            or identity != base.get("runtime_workload_identity_arn")
            or not lifecycle._runtime_config_matches(runtime, control, base)):
        raise SafeStop("Runtime ownership/configuration readback failed before IAM recovery.")
    endpoint = control.get_agent_runtime_endpoint(agentRuntimeId=base["runtime_id"], endpointName="DEFAULT")
    if endpoint.get("status") != "READY" or endpoint.get("agentRuntimeArn") != base["runtime_arn"]:
        raise SafeStop("The exact Runtime DEFAULT endpoint did not pass recovery preflight.")
    runtime_role = iam.get_role(RoleName=base["runtime_role_name"])["Role"]
    runtime_tags = {item.get("Key"): item.get("Value") for item in
                    iam.list_role_tags(RoleName=base["runtime_role_name"]).get("Tags", [])}
    runtime_policy = iam.get_role_policy(RoleName=base["runtime_role_name"],
                                         PolicyName="runtime-logs-and-identity").get("PolicyDocument")
    if (runtime_role.get("Arn") != base["runtime_role_arn"]
            or runtime_tags != {"Purpose": "udemy5-i601", "RunTag": base["tag"]}
            or runtime_policy != base.get("runtime_role_policy")):
        raise SafeStop("Runtime role ownership or policy readback failed before IAM recovery.")
    gateway = control.get_gateway(gatewayIdentifier=base["gateway_id"])
    gateway_identity = (gateway.get("workloadIdentityDetails") or {}).get("workloadIdentityArn")
    expected_auth = agentcore._jwt(base["issuer_url"] + "/.well-known/openid-configuration",
                                   base["machine_client_id"], MACHINE_SCOPE)
    gateway_tags = control.list_tags_for_resource(resourceArn=base["gateway_arn"]).get("tags")
    if (gateway.get("gatewayArn") != base["gateway_arn"]
            or gateway.get("name") != base["gateway_name"]
            or gateway.get("gatewayUrl") != base["gateway_url"]
            or gateway.get("roleArn") != base["gateway_role_arn"]
            or gateway_identity != base.get("gateway_workload_identity_arn")
            or gateway.get("authorizerType") != "CUSTOM_JWT"
            or gateway.get("authorizerConfiguration") != expected_auth
            or gateway_tags != {"Purpose": "udemy5-i601", "RunTag": base["tag"]}):
        raise SafeStop("Gateway identity/configuration ownership failed before IAM recovery.")
    target = control.get_gateway_target(gatewayIdentifier=base["gateway_id"], targetId=base["target_id"])
    target_lambda = target.get("targetConfiguration", {}).get("mcp", {}).get("lambda", {}).get("lambdaArn")
    if (target.get("name") != "updates" or target.get("gatewayArn") != base["gateway_arn"]
            or target_lambda != base["lambda_arn"]):
        raise SafeStop("Gateway target no longer points to the exact dedicated Lambda.")
    provider = control.get_oauth2_credential_provider(name=base["provider_name"])
    if (provider.get("credentialProviderArn") != base["provider_arn"]
            or provider.get("name") != base["provider_name"]):
        raise SafeStop("OAuth provider identity changed before IAM recovery.")
    if not _role_tags_match(iam, base):
        raise SafeStop("Gateway role ownership failed before IAM recovery.")


def _put_exact_gateway_policy(iam: Any, base: dict[str, Any], expected: dict[str, Any]) -> None:
    if not _role_tags_match(iam, base):
        raise SafeStop("Gateway role ownership readback failed; do not restore or change a role.")
    current = _read_gateway_policy(iam, base)
    if current is None:
        iam.put_role_policy(RoleName=base["gateway_role"], PolicyName=base["gateway_policy"],
                            PolicyDocument=json.dumps(expected, separators=(",", ":")))
        current = _read_gateway_policy(iam, base)
    if current != expected:
        raise SafeStop("Exact dedicated Lambda permission could not be restored and read back.")


def _probe_gateway_permission(iam: Any, base: dict[str, Any], runner: Any, probes: Any, token: str,
                              state: dict[str, Any], state_path: Path) -> None:
    expected = _expected_gateway_policy(base)
    if not _role_tags_match(iam, base) or _read_gateway_policy(iam, base) != expected:
        raise SafeStop("Dedicated Gateway permission differs from the exact one-function baseline.")
    state["iam_expected_policy"] = expected
    state["iam_status"] = "remove_pending"
    _write_json_private(state_path, state)
    try:
        iam.delete_role_policy(RoleName=base["gateway_role"], PolicyName=base["gateway_policy"])
        if _read_gateway_policy(iam, base) is not None:
            raise SafeStop("Gateway permission removal was not confirmed; do not issue another mutation.")
        state["iam_status"] = "removed"
        _write_json_private(state_path, state)
        time.sleep(14)
        denied = _gateway_summary(runner, probes, base, token)
        _emit("l06", "gateway_role_lambda_permission_removed", **denied)
        if not (denied.get("http_status") == 200 and denied.get("mcp_is_error") is True
                and denied.get("fixture_marker_observed") is False):
            raise SafeStop("The Gateway call did not show the expected tool-level IAM denial.")
    finally:
        _put_exact_gateway_policy(iam, base, expected)
        state["iam_status"] = "restored"
        _write_json_private(state_path, state)
    time.sleep(14)
    restored = _gateway_summary(runner, probes, base, token)
    _emit("l06", "gateway_role_lambda_permission_restored", **restored)
    if not (restored.get("http_status") == 200 and restored.get("mcp_is_error") is False
            and restored.get("fixture_marker_observed") is True):
        raise SafeStop("Gateway success did not recover after restoring the exact permission.")


def _validate_tool_input(arguments: dict[str, Any]) -> None:
    if (not isinstance(arguments, dict) or set(arguments) != {"record_id"}
            or not isinstance(arguments.get("record_id"), str)
            or not re.fullmatch(r"S07-[A-Z0-9-]{1,40}", arguments["record_id"])):
        raise ValueError("Only the fixed synthetic record_id input is accepted.")


def _guarded_gateway_summary(runner: Any, probes: Any, base: dict[str, Any], token: str,
                             arguments: dict[str, Any]) -> dict[str, Any]:
    _validate_tool_input(arguments)
    return _gateway_summary(runner, probes, base, token, arguments)


def _jwt_exp(token: str) -> int:
    try:
        pieces = token.split(".")
        if len(pieces) != 3:
            raise ValueError
        payload = pieces[1] + "=" * (-len(pieces[1]) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload.encode("ascii")))
        exp = claims.get("exp")
        if isinstance(exp, bool) or not isinstance(exp, (int, float)):
            raise ValueError
        return int(exp)
    except (ValueError, UnicodeDecodeError, json.JSONDecodeError, TypeError):
        raise SafeStop("The in-memory fixture token did not contain a readable expiry claim.") from None


def _case_l06(session: Any, base: dict[str, Any], runner: Any, probes: Any,
              state: dict[str, Any], state_path: Path) -> None:
    _start_case(state, state_path, "l06")
    iam = session.client("iam")
    _verify_fixture(session, base, runner, Path(base["work_dir"]))

    # One five-minute token is kept in memory and reused for the permission,
    # local input-guard, and expiry checks. Only a new token is requested after expiry.
    cognito = session.client("cognito-idp", region_name=REGION)
    machine = cognito.describe_user_pool_client(
        UserPoolId=base["pool_id"], ClientId=base["machine_client_id"]
    )["UserPoolClient"]
    units = machine.get("TokenValidityUnits", {}).get("AccessToken")
    if machine.get("AccessTokenValidity") != 5 or units != "minutes":
        raise SafeStop("The exact S07 M2M client must be read back at five-minute access-token validity before expiry testing.")
    token = _get_machine_token(runner, session, base)
    exp = _jwt_exp(token)
    now = int(time.time())
    if exp <= now or exp - now > MAX_WAIT_SECONDS:
        del token
        raise SafeStop("The token expiry is outside the one bounded five-minute wait window.")
    positive = _gateway_summary(runner, probes, base, token)
    if (positive.get("http_status") != 200 or positive.get("mcp_is_error") is not False
            or positive.get("fixture_marker_observed") is not True):
        del token
        raise SafeStop("Gateway positive control failed; do not remove its permission.")
    _emit("l06", "gateway_permission_positive_control", http_status=200, fixture_marker_observed=True)
    _probe_gateway_permission(iam, base, runner, probes, token, state, state_path)

    # This is an actual pre-send guard used by the wrapper that would issue
    # Gateway calls. The invalid shape is rejected locally; no AWS request is sent.
    input_rejected = False
    try:
        _guarded_gateway_summary(runner, probes, base, token, {})
    except ValueError:
        input_rejected = True
    _emit("l06", "missing_required_api_input_local_guard", rejected=input_rejected,
          gateway_request_sent=False)
    if not input_rejected:
        del token
        raise SafeStop("Local API input guard accepted a missing record_id.")
    restored = _guarded_gateway_summary(runner, probes, base, token, TOOL_ARGS)
    _emit("l06", "valid_api_input_restored", http_status=restored.get("http_status"),
          mcp_is_error=restored.get("mcp_is_error"),
          fixture_marker_observed=restored.get("fixture_marker_observed") is True)
    if restored.get("http_status") != 200 or restored.get("mcp_is_error") is not False \
            or restored.get("fixture_marker_observed") is not True:
        del token
        raise SafeStop("The valid read-only Gateway request did not pass after the local input guard.")

    wait = exp + EXPIRY_GRACE_SECONDS - int(time.time())
    if wait < 0:
        wait = 0
    if wait > MAX_WAIT_SECONDS:
        del token
        raise SafeStop("The expiry plus bounded gateway-clock margin exceeds six minutes.")
    if wait:
        time.sleep(wait)
    expired = _gateway_summary(runner, probes, base, token)
    del token
    _emit("l06", "same_fixture_token_after_expiry", http_status=expired.get("http_status"),
          fixture_marker_observed=expired.get("fixture_marker_observed") is True)
    if expired.get("http_status") not in {401, 403} or expired.get("fixture_marker_observed") is True:
        raise SafeStop("Expired-token rejection was not observed at the Gateway boundary.")
    fresh = _get_machine_token(runner, session, base)
    recovered = _gateway_summary(runner, probes, base, fresh)
    del fresh
    _emit("l06", "fresh_token_after_expiry_restored", http_status=recovered.get("http_status"),
          fixture_marker_observed=recovered.get("fixture_marker_observed") is True)
    if recovered.get("http_status") != 200 or recovered.get("mcp_is_error") is not False \
            or recovered.get("fixture_marker_observed") is not True:
        raise SafeStop("Fresh M2M token did not recover after the expiry rejection.")
    _finish_case(state, state_path, "l06")


def main() -> int:
    parser = argparse.ArgumentParser(description="Run bounded defensive S09 checks on one completed S07 fixture.")
    parser.add_argument("--account", required=True, help="12-digit account selected in the authorized console")
    parser.add_argument("--work-dir", type=Path, required=True, help="exact private S07 /tmp run directory")
    parser.add_argument("--s07-dir", type=Path, required=True, help="S07 L03 source at the fixed commit")
    parser.add_argument("case", choices=("l02", "l03", "l04", "l05", "l06"))
    args = parser.parse_args()
    if not re.fullmatch(r"[0-9]{12}", args.account):
        parser.error("--account must contain exactly 12 digits")
    work = _check_private_dir(args.work_dir, Path("/tmp"), S07_PREFIX)
    s07, runner, pkce, probes, lifecycle, agentcore = _load_fixed_s07(args.s07_dir)
    state_path = work / "state.json"
    base = _read_json_private(state_path)
    if base.get("account") != args.account:
        raise SafeStop("The selected AWS account does not match the dedicated S07 state.")
    base["work_dir"] = str(work)
    session_module = importlib.import_module("boto3")
    from botocore.config import Config
    config = Config(retries={"total_max_attempts": 1}, connect_timeout=5, read_timeout=30)
    session = session_module.Session(region_name=REGION)
    identity = session.client("sts", region_name=REGION, config=config).get_caller_identity()
    if identity.get("Account") != args.account:
        raise SafeStop("Current STS identity does not match the selected fixture account.")
    with _run_lock(work):
        extra_path = work / "s09-state.json"
        supplemental = _load_supplemental_state(extra_path, base)

        # Recover only an exact missing permission after revalidating the entire
        # dedicated fixture, Lambda target, role ownership, and saved policy.
        if supplemental.get("iam_status") in {"remove_pending", "removed"}:
            iam = session.client("iam", config=config)
            expected = supplemental.get("iam_expected_policy")
            if not isinstance(expected, dict) or expected != _expected_gateway_policy(base):
                raise SafeStop("Interrupted IAM mutation has no exact one-Lambda restore policy.")
            _verify_restore_context(session, base, lifecycle, agentcore, expected)
            _put_exact_gateway_policy(iam, base, expected)
            supplemental["iam_status"] = "restored_after_interruption"
            _write_json_private(extra_path, supplemental)
            _emit(args.case, "interrupted_iam_permission_restored_before_new_case", restored=True)

        _verify_fixture(session, base, runner, work)
        if args.case == "l02":
            _case_l02(session, base, runner, supplemental, extra_path)
        elif args.case == "l03":
            _case_l03(session, base, runner, probes, supplemental, extra_path)
        elif args.case == "l04":
            _case_l04(base, supplemental, extra_path)
        elif args.case == "l05":
            _case_l05(session, base, runner, supplemental, extra_path)
        else:
            _case_l06(session, base, runner, probes, supplemental, extra_path)
        _emit(args.case, "case_complete", fixed_s07_commit=PINNED_COMMIT,
              aws_account_match=True, region=REGION)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SafeStop as exc:
        print(f"SAFE_STOP: {exc}", file=sys.stderr, flush=True)
        raise SystemExit(2)
    except Exception as exc:
        print(f"SAFE_STOP: {type(exc).__name__}; preserve private state and inspect the dedicated fixture.",
              file=sys.stderr, flush=True)
        raise SystemExit(2)
