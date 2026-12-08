"""Provision, invoke and clean the Issue 601 Runtime/Gateway/Lambda path."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from bootstrap import bootstrap, complete_lambda_and_gateway_role
from cleanup import cleanup as cleanup_base
from integrated_agentcore import (MACHINE_SCOPE, USER_SCOPE, _gateway_identity_prefix, _jwt,
                                   capture_gateway_identity_before_cleanup, provision_gateway,
                                   verify_gateway_identity_absent)
from integrated_lifecycle import (CODE_KEY, REGION, _runtime_config_matches, expected_runtime_name,
                                  provision_runtime, remove_runtime)
from pkce_fixture import NoRedirect, obtain_fixture_tokens
from probes import gateway_call


PREFIX_ROOT = "u5-cog-s07-l03-i601-"
PURPOSE = "udemy5-i601"
CONFIG = Config(retries={"total_max_attempts": 1}, connect_timeout=10, read_timeout=30)


def _state_write(path: Path, state: dict[str, Any]) -> None:
    pending = path.with_suffix(".new")
    with pending.open("w", encoding="utf-8") as stream:
        json.dump(state, stream, indent=2, sort_keys=True)
        stream.write("\n")
    pending.replace(path)


def _workdir(path: Path) -> Path:
    work = path.resolve(strict=True)
    if (work.parent != Path("/tmp").resolve() or not work.name.startswith(PREFIX_ROOT)
            or work.stat().st_uid != os.getuid() or work.stat().st_mode & 0o077):
        raise ValueError("Use an owned private direct child of /tmp with the Issue 601 prefix")
    return work


def _safe_error(exc: BaseException) -> str:
    if isinstance(exc, ClientError):
        code = exc.response.get("Error", {}).get("Code", "ClientError")
        operation = exc.operation_name
        if all(isinstance(value, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_.:-]{0,95}", value)
               for value in (code, operation)):
            return f"{operation}:{code}"
    name = type(exc).__name__
    return name if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", name) else "RequestError"


def _new_state(account: str) -> dict[str, Any]:
    suffix = datetime.now(timezone.utc).strftime("%m%d%H%M%S") + secrets.token_hex(2)
    prefix = PREFIX_ROOT + suffix
    tag = "s07l03-i601-" + suffix
    return {
        "region": REGION,
        "account": account,
        "prefix": prefix,
        "tag": tag,
        "pool_name": prefix + "-pool",
        "resource_server_identifier": "faq",
        "resource_server_name": "S07 synthetic fixture API",
        "user_client_name": prefix + "-pkce",
        "machine_client_name": prefix + "-machine",
        "runtime_name": expected_runtime_name(prefix),
        "runtime_role_name": prefix + "-runtime-role",
        "runtime_role_arn": f"arn:aws:iam::{account}:role/{prefix}-runtime-role",
        "code_bucket": f"{prefix}-{account[-8:]}-rt-code",
        "code_key": CODE_KEY,
    }


def _validate_saved(state: dict[str, Any], account: str) -> None:
    prefix = state.get("prefix", "")
    if (state.get("account") != account or state.get("region") != REGION
            or not re.fullmatch(re.escape(PREFIX_ROOT) + r"[0-9a-f]{14}", prefix)
            or state.get("tag") != "s07l03-i601-" + prefix[len(PREFIX_ROOT):]
            or state.get("runtime_name") != expected_runtime_name(prefix)
            or state.get("code_key") != CODE_KEY
            or state.get("code_bucket") != f"{prefix}-{account[-8:]}-rt-code"):
        raise RuntimeError("Saved run state does not match the selected account and Issue 601 naming contract")


def _machine_token(session, state) -> str:
    cognito = session.client("cognito-idp", region_name=REGION, config=CONFIG)
    client = cognito.describe_user_pool_client(UserPoolId=state["pool_id"], ClientId=state["machine_client_id"])["UserPoolClient"]
    secret = client.get("ClientSecret")
    if (client.get("ClientName") != state["machine_client_name"]
            or client.get("AllowedOAuthFlows") != ["client_credentials"]
            or set(client.get("AllowedOAuthScopes", [])) != {MACHINE_SCOPE}
            or not isinstance(secret, str) or not secret):
        raise RuntimeError("M2M client readback did not match the dedicated fixture")
    basic = base64.b64encode(f"{state['machine_client_id']}:{secret}".encode()).decode("ascii")
    del secret
    request = urllib.request.Request(
        f"https://{state['domain_host']}/oauth2/token",
        data=urllib.parse.urlencode({"grant_type": "client_credentials", "client_id": state["machine_client_id"],
                                     "scope": MACHINE_SCOPE}).encode("ascii"),
        headers={"Authorization": f"Basic {basic}", "Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    del basic
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    try:
        with opener.open(request, timeout=20) as response:
            payload = json.loads(response.read(256 * 1024))
    except urllib.error.HTTPError as exc:
        status = exc.code
        exc.close()
        raise RuntimeError(f"M2M token endpoint returned HTTP {status}") from None
    except (TimeoutError, urllib.error.URLError, ValueError, json.JSONDecodeError):
        raise RuntimeError("M2M token request failed safely") from None
    token = payload.get("access_token") if isinstance(payload, dict) else None
    if not isinstance(token, str) or not token:
        raise RuntimeError("M2M token response was incomplete")
    return token


def _runtime_url(state: dict[str, Any]) -> str:
    runtime_id = state.get("runtime_id")
    runtime_name = state["runtime_name"]
    expected_prefix = runtime_name + "-"
    if not isinstance(runtime_id, str) or not re.fullmatch(re.escape(expected_prefix) + r"[A-Za-z0-9]{10}", runtime_id):
        raise RuntimeError("Runtime ID did not match the exact derived name")
    expected_arn = f"arn:aws:bedrock-agentcore:{REGION}:{state['account']}:runtime/{runtime_id}"
    if state.get("runtime_arn") != expected_arn:
        raise RuntimeError("Runtime ARN did not match the selected account")
    return f"https://bedrock-agentcore.{REGION}.amazonaws.com/runtimes/{urllib.parse.quote(expected_arn, safe='')}/invocations?qualifier=DEFAULT"


def _invoke_runtime(state: dict[str, Any], token: str) -> dict[str, Any]:
    if not isinstance(token, str) or not token:
        raise ValueError("Runtime token is required")
    request = urllib.request.Request(
        _runtime_url(state), data=b"{}", method="POST",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                 "X-Amzn-Bedrock-AgentCore-Runtime-Session-Id": str(uuid.uuid4())},
    )
    del token
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    try:
        with opener.open(request, timeout=30) as response:
            status = response.status
            raw = response.read(64 * 1024 + 1)
            content_type = response.headers.get("Content-Type", "")
    except urllib.error.HTTPError as exc:
        status = exc.code
        try:
            raw = exc.read(64 * 1024 + 1)
            content_type = exc.headers.get("Content-Type", "")
        except OSError:
            raw, content_type = b"", ""
        exc.close()
    except (TimeoutError, urllib.error.URLError) as exc:
        return {"http_status": None, "error_code": _safe_error(exc), "fixture_marker_observed": False}
    result: dict[str, Any] = {"http_status": status, "fixture_marker_observed": False}
    if len(raw) > 64 * 1024:
        result["error_code"] = "response_too_large"
        return result
    if status in {200, 201, 202}:
        try:
            body = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            body = None
        if isinstance(body, dict):
            stage = body.get("stage")
            if isinstance(stage, str) and re.fullmatch(r"[a-z_]{1,40}", stage):
                result["stage"] = stage
            for key in ("gateway_http_status", "gateway_mcp_error", "fixture_marker_observed", "error_code"):
                value = body.get(key)
                if isinstance(value, (str, int, bool)) or value is None:
                    result[key] = value
            result["fixture_marker_observed"] = body.get("fixture_marker_observed") is True
        elif "text/event-stream" in content_type.lower():
            for line in raw.splitlines():
                if line.startswith(b"data:"):
                    try:
                        body = json.loads(line[5:].strip().decode("utf-8"))
                    except (UnicodeDecodeError, json.JSONDecodeError):
                        continue
                    if isinstance(body, dict) and body.get("fixture_marker_observed") is True:
                        result["fixture_marker_observed"] = True
    return result


def _gateway_summary(value: dict[str, Any]) -> dict[str, Any]:
    allowed = ("http_status", "error_code", "mcp_is_error")
    summary = {key: value.get(key) for key in allowed if key in value}
    tool_result = value.get("tool_result")
    summary["fixture_marker_observed"] = (
        value.get("http_status") == 200 and value.get("mcp_is_error") is False
        and isinstance(tool_result, dict) and tool_result.get("fixture") == "S07_OK"
        and tool_result.get("synthetic") is True
    )
    return summary


def _pretest_readback(session, state):
    control = session.client("bedrock-agentcore-control", region_name=REGION, config=CONFIG)
    iam = session.client("iam", config=CONFIG)
    runtime = control.get_agent_runtime(agentRuntimeId=state["runtime_id"])
    identity = (runtime.get("workloadIdentityDetails") or {}).get("workloadIdentityArn")
    if (runtime.get("status") != "READY" or not _runtime_config_matches(runtime, control, state)
            or identity != state.get("runtime_workload_identity_arn")):
        raise RuntimeError("Runtime exact configuration or managed identity readback changed before test")
    endpoint = control.get_agent_runtime_endpoint(agentRuntimeId=state["runtime_id"], endpointName="DEFAULT")
    if endpoint.get("status") != "READY" or endpoint.get("agentRuntimeArn") != state["runtime_arn"]:
        raise RuntimeError("Runtime DEFAULT endpoint was not ready for the saved Runtime")
    role = iam.get_role(RoleName=state["runtime_role_name"])["Role"]
    role_tags = {item["Key"]: item["Value"] for item in iam.list_role_tags(RoleName=state["runtime_role_name"]).get("Tags", [])}
    policy = iam.get_role_policy(RoleName=state["runtime_role_name"], PolicyName="runtime-logs-and-identity")
    if (role.get("Arn") != state["runtime_role_arn"] or role_tags != {"Purpose": PURPOSE, "RunTag": state["tag"]}
            or policy.get("PolicyDocument") != state.get("runtime_role_policy")):
        raise RuntimeError("Runtime role or exact Identity permission policy changed before test")

    gateway = control.get_gateway(gatewayIdentifier=state["gateway_id"])
    gateway_identity = (gateway.get("workloadIdentityDetails") or {}).get("workloadIdentityArn")
    expected_authorizer = _jwt(state["issuer_url"] + "/.well-known/openid-configuration",
                               state["machine_client_id"], MACHINE_SCOPE)
    tags = control.list_tags_for_resource(resourceArn=state["gateway_arn"]).get("tags")
    if (gateway.get("gatewayArn") != state["gateway_arn"]
            or gateway.get("name") != state["gateway_name"]
            or gateway.get("gatewayUrl") != state["gateway_url"]
            or gateway.get("roleArn") != state["gateway_role_arn"]
            or gateway_identity != state.get("gateway_workload_identity_arn")
            or not isinstance(gateway_identity, str) or not gateway_identity.startswith(_gateway_identity_prefix(state))
            or gateway.get("authorizerType") != "CUSTOM_JWT"
            or gateway.get("authorizerConfiguration") != expected_authorizer
            or tags != {"Purpose": PURPOSE, "RunTag": state["tag"]}):
        raise RuntimeError("Gateway exact URL, role, scope, or ownership tags changed before test")
    target = control.get_gateway_target(gatewayIdentifier=state["gateway_id"], targetId=state["target_id"])
    target_lambda = target.get("targetConfiguration", {}).get("mcp", {}).get("lambda", {}).get("lambdaArn")
    if (target.get("name") != "updates" or target_lambda != state.get("lambda_arn")
            or target.get("gatewayArn") != state["gateway_arn"]):
        raise RuntimeError("Gateway target no longer points to the exact dedicated Lambda")
    provider = control.get_oauth2_credential_provider(name=state["provider_name"])
    if (provider.get("credentialProviderArn") != state["provider_arn"]
            or provider.get("name") != state["provider_name"]):
        raise RuntimeError("OAuth provider identity changed before test")
    print("RUNTIME_IDENTITY_PROVIDER_GATEWAY_TARGET_READBACK_CONFIRMED=true", flush=True)


def _test(session, state, outcomes_path, save):
    if outcomes_path.exists() or state.get("test_started"):
        raise RuntimeError("This run already attempted the test; read saved results before taking action")
    required = ("pool_id", "domain_host", "fixture_username", "user_client_id", "machine_client_id",
                "provider_arn", "gateway_url", "gateway_workload_identity_arn", "target_id", "runtime_id",
                "runtime_workload_identity_arn")
    if any(not state.get(key) for key in required):
        raise RuntimeError("Provisioning is incomplete; preserve state")
    _pretest_readback(session, state)
    state["test_started"] = True
    save()
    cognito = session.client("cognito-idp", region_name=REGION, config=CONFIG)
    password = "Aa7!" + secrets.token_urlsafe(26)
    cognito.admin_set_user_password(UserPoolId=state["pool_id"], Username=state["fixture_username"],
                                   Password=password, Permanent=True)
    user = obtain_fixture_tokens(domain_host=state["domain_host"], client_id=state["user_client_id"],
                                 username=state["fixture_username"], password=password,
                                 scope=f"openid {USER_SCOPE}")
    del password
    machine = _machine_token(session, state)
    outcomes: dict[str, dict[str, Any]] = {}

    def capture(name, result):
        outcomes[name] = result
        outcomes_path.write_text(json.dumps(outcomes, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(json.dumps({name: result}, sort_keys=True), flush=True)

    args = {"record_id": "S07-DEMO"}
    gw_user = _gateway_summary(gateway_call(state["gateway_url"], user["access_token"], "updates___get_status", args))
    gw_machine = _gateway_summary(gateway_call(state["gateway_url"], machine, "updates___get_status", args))
    capture("gateway_user_access", gw_user)
    capture("gateway_m2m_access", gw_machine)
    runtime_user = _invoke_runtime(state, user["access_token"])
    capture("runtime_user_access", runtime_user)
    runtime_id = _invoke_runtime(state, user["id_token"])
    capture("runtime_user_id_token", runtime_id)
    runtime_machine = _invoke_runtime(state, machine)
    capture("runtime_m2m_access", runtime_machine)

    runtime_ok = (runtime_user.get("http_status") == 200
                  and runtime_user.get("stage") == "gateway_result"
                  and runtime_user.get("gateway_http_status") == 200
                  and runtime_user.get("gateway_mcp_error") is False
                  and runtime_user.get("fixture_marker_observed") is True)
    gateway_ok = (gw_machine.get("http_status") == 200 and gw_machine.get("mcp_is_error") is False
                  and gw_machine.get("fixture_marker_observed") is True)
    gateway_user_denied = gw_user.get("http_status") in {401, 403}
    runtime_id_denied = runtime_id.get("http_status") in {401, 403}
    runtime_machine_denied = runtime_machine.get("http_status") in {401, 403}
    if runtime_ok and gateway_ok:
        expected_policy = {"Version": "2012-10-17", "Statement": [{
            "Effect": "Allow", "Action": "lambda:InvokeFunction", "Resource": state["lambda_arn"],
        }]}
        iam = session.client("iam", config=CONFIG)
        current = iam.get_role_policy(RoleName=state["gateway_role"], PolicyName=state["gateway_policy"])
        if current.get("PolicyDocument") != expected_policy:
            raise RuntimeError("Gateway Lambda permission policy did not match the dedicated fixture")
        state["gateway_policy_removal_attempted"] = True
        save()
        iam.delete_role_policy(RoleName=state["gateway_role"], PolicyName=state["gateway_policy"])
        try:
            iam.get_role_policy(RoleName=state["gateway_role"], PolicyName=state["gateway_policy"])
        except iam.exceptions.NoSuchEntityException:
            pass
        else:
            raise RuntimeError("Gateway Lambda permission removal could not be confirmed")
        time.sleep(14)
        after_iam = _invoke_runtime(state, user["access_token"])
        capture("runtime_after_gateway_lambda_permission_removed", after_iam)
        iam_stage_denied = (after_iam.get("http_status") == 200
                            and after_iam.get("stage") == "gateway_result"
                            and after_iam.get("gateway_http_status") == 200
                            and after_iam.get("gateway_mcp_error") is True
                            and after_iam.get("fixture_marker_observed") is False)
    else:
        capture("runtime_after_gateway_lambda_permission_removed", {
            "skipped": True, "reason": "positive Gateway and Runtime baselines were not both confirmed",
        })
        print("IAM_NEGATIVE_SKIPPED_WITHOUT_POSITIVE_BASELINES=true", flush=True)
        iam_stage_denied = False
    expected = (gateway_user_denied and gateway_ok and runtime_ok and runtime_id_denied
                and runtime_machine_denied and iam_stage_denied)
    print(f"INTEGRATED_CASE_OUTCOMES_MATCHED={str(expected).lower()}", flush=True)
    del user
    del machine
    return outcomes, expected


def main() -> int:
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("--account", required=True)
    parser.add_argument("--work-dir", type=Path, required=True)
    parser.add_argument("--code-zip", type=Path, help="locked ARM64 Python 3.12 Runtime archive")
    parser.add_argument("phase", choices=("provision", "resume", "test", "cleanup"))
    args = parser.parse_args()
    if not re.fullmatch(r"[0-9]{12}", args.account):
        parser.error("--account must be the exact 12-digit account ID selected in the authorized console")
    work = _workdir(args.work_dir)
    state_path, outcomes_path = work / "state.json", work / "outcomes.json"
    session = boto3.Session(region_name=REGION)
    identity = session.client("sts", config=CONFIG).get_caller_identity()
    if identity.get("Account") != args.account:
        raise RuntimeError("Selected account did not match current STS identity")
    print("SELECTED_ACCOUNT_AND_TOKYO_CONTEXT_MATCH=true", flush=True)

    if args.phase == "provision":
        if state_path.exists() or outcomes_path.exists():
            raise RuntimeError("This private run directory already has state or outcomes")
        if not args.code_zip:
            parser.error("--code-zip is required for provision")
        state = _new_state(identity["Account"])
        _state_write(state_path, state)
    else:
        if not state_path.is_file():
            raise RuntimeError("Private state.json is missing; refusing to infer resources")
        state = json.loads(state_path.read_text(encoding="utf-8"))
        _validate_saved(state, identity["Account"])

    def save(current=None):
        if current is not None and current is not state:
            raise RuntimeError("Cleanup tried to save a different run")
        _state_write(state_path, state)

    if args.phase == "provision":
        _, password = bootstrap(session, state, save)
        del password
        provision_gateway(session, state, save)
        state["runtime_authorizer"] = {"customJWTAuthorizer": {
            "discoveryUrl": state["issuer_url"] + "/.well-known/openid-configuration",
            "allowedClients": [state["user_client_id"]],
            "allowedScopes": [USER_SCOPE],
            "customClaims": [{"inboundTokenClaimName": "token_use", "inboundTokenClaimValueType": "STRING",
                              "authorizingClaimMatchValue": {"claimMatchOperator": "EQUALS",
                                                               "claimMatchValue": {"matchValueString": "access"}}}],
        }}
        state["runtime_environment"] = {
            "OAUTH_PROVIDER_NAME": state["provider_name"],
            "GATEWAY_URL": state["gateway_url"],
        }
        save()
        provision_runtime(session, state, save, args.code_zip)
        print("DEDICATED_INTEGRATED_ENVIRONMENT_PROVISIONED=true", flush=True)
        return 0

    if args.phase == "resume":
        if args.code_zip is None:
            parser.error("--code-zip is required for resume")
        if any(state.get(key) for key in ("provider_name", "gateway_id", "runtime_create_attempted", "test_started")):
            raise RuntimeError("Provider, Gateway, Runtime or test work already started; inspect state and cleanup")
        complete_lambda_and_gateway_role(session, state, save)
        provision_gateway(session, state, save)
        state["runtime_authorizer"] = {"customJWTAuthorizer": {
            "discoveryUrl": state["issuer_url"] + "/.well-known/openid-configuration",
            "allowedClients": [state["user_client_id"]], "allowedScopes": [USER_SCOPE],
            "customClaims": [{"inboundTokenClaimName": "token_use", "inboundTokenClaimValueType": "STRING",
                              "authorizingClaimMatchValue": {"claimMatchOperator": "EQUALS",
                                                               "claimMatchValue": {"matchValueString": "access"}}}],
        }}
        state["runtime_environment"] = {"OAUTH_PROVIDER_NAME": state["provider_name"], "GATEWAY_URL": state["gateway_url"]}
        save()
        provision_runtime(session, state, save, args.code_zip)
        print("DEDICATED_INTEGRATED_ENVIRONMENT_PROVISIONED=true", flush=True)
        return 0

    if args.phase == "test":
        _, expected = _test(session, state, outcomes_path, save)
        return 0 if expected else 1

    try:
        remove_runtime(session, state, save)
    except Exception as exc:
        print(f"RUNTIME_CLEANUP_STOPPED={_safe_error(exc)}; retain private state", flush=True)
        return 2
    try:
        capture_gateway_identity_before_cleanup(session, state, save)
        cleanup_base(session, state, save)
        verify_gateway_identity_absent(session, state, save)
    except Exception as exc:
        print(f"CONNECTED_RESOURCE_CLEANUP_STOPPED={_safe_error(exc)}; retain private state", flush=True)
        return 2
    print("DEDICATED_AWS_CLEANUP_FINISHED=true", flush=True)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (Exception, KeyboardInterrupt) as exc:
        print(f"INTEGRATED_EXERCISE_STOPPED={_safe_error(exc)}; preserve private state and inspect resources", flush=True)
        raise SystemExit(2) from None
