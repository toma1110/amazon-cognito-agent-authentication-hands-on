"""Fail-closed cleanup for the dedicated Cognito S07 L03 exercise."""

from __future__ import annotations

import re
import time
from typing import Any, Callable

from botocore.config import Config
from botocore.exceptions import ClientError


REGION = "ap-northeast-1"
PREFIX_ROOT = "u5-cog-s07-l03-i601-"
PURPOSE = "udemy5-i601"
WAIT_SECONDS = 120
POLL_SECONDS = 4
AWS_CONFIG = Config(
    connect_timeout=5,
    read_timeout=10,
    retries={"total_max_attempts": 1, "mode": "standard"},
)


class CleanupStopped(RuntimeError):
    """Cleanup stopped safely; the state file must be retained."""


def _error_code(exc: BaseException) -> str | None:
    if isinstance(exc, ClientError):
        return exc.response.get("Error", {}).get("Code")
    return None


def _is_missing(exc: BaseException) -> bool:
    return _error_code(exc) in {
        "ResourceNotFoundException",
        "ResourceNotFound",
        "NoSuchEntity",
    }


def _call(label: str, fn: Callable[..., Any], **kwargs: Any) -> Any:
    try:
        return fn(**kwargs)
    except Exception as exc:
        raise CleanupStopped(
            f"Cleanup stopped during {label} ({type(exc).__name__}); preserve state."
        ) from None


def _call_missing(label: str, fn: Callable[..., Any], **kwargs: Any) -> Any | None:
    try:
        return fn(**kwargs)
    except Exception as exc:
        if _is_missing(exc):
            return None
        raise CleanupStopped(
            f"Cleanup stopped during {label} ({type(exc).__name__}); preserve state."
        ) from None


def _tags_match(tags: Any, run_tag: str) -> bool:
    if isinstance(tags, dict):
        actual = tags
    elif isinstance(tags, list):
        actual = {
            item.get("Key"): item.get("Value")
            for item in tags
            if isinstance(item, dict)
        }
    else:
        actual = {}
    return (
        actual.get("Purpose") == PURPOSE
        and actual.get("RunTag") == run_tag
    )


def _owned_name(value: Any, prefix: str) -> bool:
    return isinstance(value, str) and (value == prefix or value.startswith(prefix + "-"))


def _save_step(state: dict[str, Any], save: Callable[[dict[str, Any]], Any], key: str) -> None:
    state.setdefault("cleanup", {})[key] = "verified absent or scheduled"
    save(state)


def _role_name(role_ref: str) -> str:
    if role_ref.startswith("arn:"):
        if ":role/" not in role_ref:
            raise CleanupStopped("Cleanup stopped: a recorded role ARN is malformed; preserve state.")
        return role_ref.split(":role/", 1)[1].rsplit("/", 1)[-1]
    return role_ref.rsplit("/", 1)[-1]


def _role_arn_matches(role_ref: str, actual_arn: str, account: str) -> bool:
    if ":role/" not in actual_arn or f":{account}:role/" not in actual_arn:
        return False
    if role_ref.startswith("arn:"):
        return role_ref == actual_arn
    path_and_name = actual_arn.split(":role/", 1)[1]
    return role_ref == path_and_name or role_ref == path_and_name.rsplit("/", 1)[-1] and "/" not in path_and_name


def _role_ref_matches(role_ref: str, role: dict[str, Any], account: str) -> bool:
    actual_arn = role.get("Arn", "")
    actual_name = role.get("RoleName", "")
    return _role_arn_matches(role_ref, actual_arn, account) and _role_name(role_ref) == actual_name


def _list_all(client: Any, operation: str, result_key: str, **kwargs: Any) -> list[dict[str, Any]]:
    method = getattr(client, operation)
    out: list[dict[str, Any]] = []
    marker = None
    while True:
        params = dict(kwargs)
        if marker:
            params["Marker"] = marker
        response = _call(operation, method, **params)
        out.extend(response.get(result_key, []))
        if not response.get("IsTruncated"):
            return out
        marker = response.get("Marker")
        if not marker:
            raise CleanupStopped(f"Cleanup stopped during {operation}; pagination was incomplete.")


def _wait_absent(
    label: str,
    get_fn: Callable[[], Any],
    deadline: float,
    absent: Callable[[Any], bool] | None = None,
) -> None:
    while time.monotonic() < deadline:
        try:
            result = get_fn()
        except Exception as exc:
            if _is_missing(exc):
                return
            raise CleanupStopped(
                f"Cleanup stopped while verifying {label} ({type(exc).__name__}); preserve state."
            ) from None
        if absent and absent(result):
            return
        time.sleep(min(POLL_SECONDS, max(0.0, deadline - time.monotonic())))
    raise CleanupStopped(f"Cleanup timed out verifying {label}; preserve state.")


def _resource_tags(control: Any, arn: str, run_tag: str) -> bool:
    response = _call("resource ownership tags", control.list_tags_for_resource, resourceArn=arn)
    return _tags_match(response.get("tags"), run_tag)


def _cleanup_harness(control: Any, state: dict[str, Any], save: Callable[..., Any], deadline: float) -> None:
    harness_id = state.get("harness_id")
    if not harness_id:
        return
    expected_arn = state.get("harness_arn")
    expected_name = state.get("harness_name")
    expected_role = state.get("harness_role")
    try:
        response = control.get_harness(harnessId=harness_id)
    except Exception as exc:
        if _is_missing(exc):
            _save_step(state, save, "harness")
            return
        raise CleanupStopped(
            f"Cleanup stopped checking Harness ({type(exc).__name__}); preserve state."
        ) from None
    item = response.get("harness") or {}
    if (
        not expected_arn
        or item.get("arn") != expected_arn
        or item.get("harnessId") != harness_id
        or item.get("harnessName") != expected_name
        or expected_name != state["prefix"].replace("-", "_")
        or not _resource_tags(control, expected_arn, state["tag"])
            or (expected_role and not _role_arn_matches(expected_role, item.get("executionRoleArn", ""), state["account"]))
    ):
        raise CleanupStopped("Cleanup stopped: Harness ownership/configuration mismatch; preserve state.")
    _call("Harness deletion", control.delete_harness, harnessId=harness_id, deleteManagedMemory=False)
    _wait_absent(
        "Harness",
        lambda: control.get_harness(harnessId=harness_id),
        deadline,
    )
    _save_step(state, save, "harness")


def _cleanup_target_and_gateway(
    control: Any,
    state: dict[str, Any],
    save: Callable[..., Any],
    deadline: float,
) -> None:
    gateway_id = state.get("gateway_id")
    gateway_arn = state.get("gateway_arn")
    target_id = state.get("target_id")
    gateway_name = state.get("gateway_name")

    if gateway_id and target_id:
        try:
            target = control.get_gateway_target(gatewayIdentifier=gateway_id, targetId=target_id)
        except Exception as exc:
            if not _is_missing(exc):
                raise CleanupStopped(
                    f"Cleanup stopped checking Gateway target ({type(exc).__name__}); preserve state."
                ) from None
            _save_step(state, save, "gateway_target")
        else:
            if (
                target.get("gatewayArn") != gateway_arn
                or target.get("targetId") != target_id
                or target.get("name") != "updates"
                or not _resource_tags(control, gateway_arn, state["tag"])
                or not state.get("lambda_arn")
                or target.get("targetConfiguration", {}).get("mcp", {}).get("lambda", {}).get("lambdaArn") != state["lambda_arn"]
            ):
                raise CleanupStopped("Cleanup stopped: Gateway target ownership mismatch; preserve state.")
            _call(
                "Gateway target deletion",
                control.delete_gateway_target,
                gatewayIdentifier=gateway_id,
                targetId=target_id,
            )
            _wait_absent(
                "Gateway target",
                lambda: control.get_gateway_target(gatewayIdentifier=gateway_id, targetId=target_id),
                deadline,
            )
            _save_step(state, save, "gateway_target")

    if gateway_id:
        try:
            gateway = control.get_gateway(gatewayIdentifier=gateway_id)
        except Exception as exc:
            if not _is_missing(exc):
                raise CleanupStopped(
                    f"Cleanup stopped checking Gateway ({type(exc).__name__}); preserve state."
                ) from None
            _save_step(state, save, "gateway")
            return
        if (
            not gateway_arn
            or gateway.get("gatewayId") != gateway_id
            or gateway.get("gatewayArn") != gateway_arn
            or (gateway_name and gateway.get("name") != gateway_name)
            or not _owned_name(gateway.get("name"), state["prefix"])
            or not _resource_tags(control, gateway_arn, state["tag"])
            or (state.get("gateway_role") and not _role_arn_matches(state["gateway_role"], gateway.get("roleArn", ""), state["account"]))
        ):
            raise CleanupStopped("Cleanup stopped: Gateway ownership/configuration mismatch; preserve state.")
        _call("Gateway deletion", control.delete_gateway, gatewayIdentifier=gateway_id)
        _wait_absent(
            "Gateway",
            lambda: control.get_gateway(gatewayIdentifier=gateway_id),
            deadline,
        )
        _save_step(state, save, "gateway")


def _cleanup_provider(
    control: Any,
    secrets: Any,
    state: dict[str, Any],
    save: Callable[..., Any],
    deadline: float,
) -> None:
    name = state.get("provider_name")
    expected_arn = state.get("provider_arn")
    expected_secret_arn = state.get("provider_secret_arn")
    if name:
        try:
            provider = control.get_oauth2_credential_provider(name=name)
        except Exception as exc:
            if not _is_missing(exc):
                raise CleanupStopped(
                    f"Cleanup stopped checking OAuth provider ({type(exc).__name__}); preserve state."
                ) from None
            _save_step(state, save, "oauth_provider")
        else:
            if (
                not expected_arn
                or provider.get("name") != name
                or provider.get("credentialProviderArn") != expected_arn
                or not _owned_name(name, state["prefix"])
                or (expected_secret_arn and (provider.get("clientSecretArn") or {}).get("secretArn") != expected_secret_arn)
            ):
                raise CleanupStopped("Cleanup stopped: OAuth provider ownership mismatch; preserve state.")
            _call("OAuth provider deletion", control.delete_oauth2_credential_provider, name=name)
            _wait_absent(
                "OAuth provider",
                lambda: control.get_oauth2_credential_provider(name=name),
                deadline,
            )
            _save_step(state, save, "oauth_provider")

    if expected_secret_arn:
        try:
            secret = secrets.describe_secret(SecretId=expected_secret_arn)
        except Exception as exc:
            if not _is_missing(exc):
                raise CleanupStopped(
                    f"Cleanup stopped checking managed OAuth secret ({type(exc).__name__}); preserve state."
                ) from None
            _save_step(state, save, "oauth_secret")
            return
        if secret.get("ARN") != expected_secret_arn:
            raise CleanupStopped("Cleanup stopped: managed OAuth secret ARN mismatch; preserve state.")
        if secret.get("DeletedDate"):
            _save_step(state, save, "oauth_secret")
            return
        if not _tags_match(secret.get("Tags"), state["tag"]):
            raise CleanupStopped(
                "Managed OAuth secret remains without the exact run ownership tags; preserve state for manual checked cleanup."
            )
        _call(
            "managed OAuth secret scheduling",
            secrets.delete_secret,
            SecretId=expected_secret_arn,
            RecoveryWindowInDays=7,
        )
        observed = _call("managed OAuth secret verification", secrets.describe_secret, SecretId=expected_secret_arn)
        if observed.get("ARN") != expected_secret_arn or not observed.get("DeletedDate"):
            raise CleanupStopped("Managed OAuth secret deletion was not verified; preserve state.")
        _save_step(state, save, "oauth_secret")


def _cleanup_lambda(functions: Any, logs: Any, state: dict[str, Any], save: Callable[..., Any], deadline: float) -> None:
    name = state.get("lambda_name")
    expected_arn = state.get("lambda_arn")
    expected_role = state.get("lambda_role")
    if not name:
        return
    lambda_owned = False
    try:
        config = functions.get_function_configuration(FunctionName=name)
    except Exception as exc:
        if not _is_missing(exc):
            raise CleanupStopped(
                f"Cleanup stopped checking Lambda ({type(exc).__name__}); preserve state."
            ) from None
        lambda_owned = state.get("cleanup", {}).get("lambda") == "verified owned Lambda absent"
        if not lambda_owned:
            _save_step(state, save, "lambda")
    else:
        actual_role = config.get("Role", "")
        if (
            not expected_arn
            or config.get("FunctionArn") != expected_arn
            or config.get("FunctionName") != name
            or not _owned_name(name, state["prefix"])
            or (expected_role and not _role_arn_matches(expected_role, actual_role, state["account"]))
            or not _tags_match(_call("Lambda ownership tags", functions.list_tags, Resource=expected_arn).get("Tags"), state["tag"])
        ):
            raise CleanupStopped("Cleanup stopped: Lambda ownership/configuration mismatch; preserve state.")
        lambda_owned = True
        _call("Lambda deletion", functions.delete_function, FunctionName=name)
        _wait_absent(
            "Lambda function",
            lambda: functions.get_function_configuration(FunctionName=name),
            deadline,
        )
        state.setdefault("cleanup", {})["lambda"] = "verified owned Lambda absent"
        save(state)

    # Only inspect/delete a log group after the exact Lambda ownership was proven.
    if not lambda_owned:
        state.setdefault("observations", []).append("Lambda log group left untouched because function ownership was not verified.")
        save(state)
        return
    group_name = f"/aws/lambda/{name}"
    groups = _call("Lambda log group ownership lookup", logs.describe_log_groups, logGroupNamePrefix=group_name).get("logGroups", [])
    if any(group.get("logGroupName") == group_name for group in groups):
        _call("Lambda log group deletion", logs.delete_log_group, logGroupName=group_name)
        while time.monotonic() < deadline:
            remaining = _call(
                "Lambda log group verification",
                logs.describe_log_groups,
                logGroupNamePrefix=group_name,
            ).get("logGroups", [])
            if not any(group.get("logGroupName") == group_name for group in remaining):
                _save_step(state, save, "lambda_log_group")
                break
            time.sleep(min(POLL_SECONDS, max(0.0, deadline - time.monotonic())))
        else:
            raise CleanupStopped("Cleanup timed out verifying Lambda log group; preserve state.")
    else:
        _save_step(state, save, "lambda_log_group")


def _cleanup_roles(iam: Any, state: dict[str, Any], save: Callable[..., Any]) -> None:
    roles = (
        ("harness_role", "harness_policy"),
        ("gateway_role", "gateway_policy"),
        ("lambda_role", None),
    )
    seen: set[str] = set()
    for role_key, policy_key in roles:
        role_ref = state.get(role_key)
        if not role_ref:
            continue
        name = _role_name(role_ref)
        if name in seen:
            raise CleanupStopped("Cleanup stopped: a role is recorded for multiple components; verify ownership before deletion.")
        seen.add(name)
        try:
            role = iam.get_role(RoleName=name).get("Role") or {}
        except Exception as exc:
            if _is_missing(exc):
                _save_step(state, save, role_key)
                continue
            raise CleanupStopped(
                f"Cleanup stopped checking IAM role ({type(exc).__name__}); preserve state."
            ) from None
        tags = _list_all(iam, "list_role_tags", "Tags", RoleName=name)
        owned = _owned_name(name, state["prefix"]) or _tags_match(tags, state["tag"])
        if not owned or not _role_ref_matches(role_ref, role, state["account"]):
            raise CleanupStopped("Cleanup stopped: IAM role ownership mismatch; preserve state.")

        inline_names = _list_all(iam, "list_role_policies", "PolicyNames", RoleName=name)
        recorded_policy = state.get(policy_key) if policy_key else None
        for inline_name in inline_names:
            if inline_name != recorded_policy:
                raise CleanupStopped("Cleanup stopped: unrecorded inline IAM policy remains; preserve state.")
        if recorded_policy and recorded_policy in inline_names:
            _call("recorded inline policy deletion", iam.delete_role_policy, RoleName=name, PolicyName=recorded_policy)

        attached = _list_all(iam, "list_attached_role_policies", "AttachedPolicies", RoleName=name)
        profiles = _list_all(iam, "list_instance_profiles_for_role", "InstanceProfiles", RoleName=name)
        remaining_inline = _list_all(iam, "list_role_policies", "PolicyNames", RoleName=name)
        if attached or profiles or remaining_inline:
            raise CleanupStopped(
                "Cleanup stopped: IAM role has attached policies, instance profiles, or inline policies; preserve state."
            )
        _call("dedicated IAM role deletion", iam.delete_role, RoleName=name)
        try:
            iam.get_role(RoleName=name)
        except Exception as exc:
            if not _is_missing(exc):
                raise CleanupStopped(
                    f"Cleanup stopped verifying IAM role deletion ({type(exc).__name__}); preserve state."
                ) from None
        else:
            raise CleanupStopped("Cleanup could not verify IAM role deletion; preserve state.")
        _save_step(state, save, role_key)


def _cleanup_cognito(cognito: Any, state: dict[str, Any], save: Callable[..., Any], deadline: float) -> None:
    pool_id = state.get("pool_id")
    domain = state.get("domain_prefix")

    if domain:
        response = _call_missing("Cognito domain ownership lookup", cognito.describe_user_pool_domain, Domain=domain)
        if response is None:
            _save_step(state, save, "cognito_domain")
            response = {}
        description = response.get("DomainDescription") or {}
        owner = description.get("UserPoolId")
        if owner not in (None, "None", ""):
            if not pool_id or owner != pool_id:
                raise CleanupStopped("Cleanup stopped: Cognito domain owner mismatch; preserve state.")
            _call("Cognito domain deletion", cognito.delete_user_pool_domain, UserPoolId=pool_id, Domain=domain)

            def domain_gone(result: dict[str, Any]) -> bool:
                current = (result.get("DomainDescription") or {}).get("UserPoolId")
                if current not in (None, "None", "", pool_id):
                    raise CleanupStopped("Cleanup stopped: Cognito domain owner changed; preserve state.")
                return current in (None, "None", "")

            _wait_absent(
                "Cognito domain",
                lambda: cognito.describe_user_pool_domain(Domain=domain),
                deadline,
                absent=domain_gone,
            )
        _save_step(state, save, "cognito_domain")

    if pool_id:
        response = _call_missing("Cognito pool ownership lookup", cognito.describe_user_pool, UserPoolId=pool_id)
        if response is None:
            _save_step(state, save, "cognito_pool")
            return
        pool = response.get("UserPool") or {}
        tags = pool.get("UserPoolTags") or {}
        pool_name = pool.get("Name") or ""
        if (
            pool.get("Id") != pool_id
            or pool.get("DeletionProtection") != "INACTIVE"
            or not _owned_name(pool_name, state["prefix"])
            or not _tags_match(tags, state["tag"])
        ):
            raise CleanupStopped("Cleanup stopped: Cognito Pool ownership/configuration mismatch; preserve state.")
        _call("Cognito Pool deletion", cognito.delete_user_pool, UserPoolId=pool_id)
        _wait_absent(
            "Cognito Pool",
            lambda: cognito.describe_user_pool(UserPoolId=pool_id),
            deadline,
        )
        _save_step(state, save, "cognito_pool")


def cleanup(session: Any, state: dict[str, Any], save: Callable[[dict[str, Any]], Any]) -> list[str]:
    """Delete only exact, tagged resources recorded in the exercise state.

    The callback is bounded to a single two-minute wait deadline. It never prints
    state, identifiers, credentials, or AWS error text. The caller owns state-file
    persistence and directory cleanup.
    """
    if not isinstance(state, dict) or not callable(save):
        raise CleanupStopped("Cleanup stopped: invalid state/save input; preserve state.")
    if state.get("region") != REGION:
        raise CleanupStopped("Cleanup stopped: state is not for the dedicated Tokyo region; preserve state.")
    prefix = state.get("prefix", "")
    run_tag = state.get("tag", "")
    account = str(state.get("account", ""))
    if not prefix.startswith(PREFIX_ROOT) or not re.fullmatch(r"[A-Za-z0-9-]{1,128}", prefix):
        raise CleanupStopped("Cleanup stopped: dedicated resource prefix is invalid; preserve state.")
    if not run_tag or not re.fullmatch(r"[A-Za-z0-9-]{1,128}", run_tag) or not account.isdigit():
        raise CleanupStopped("Cleanup stopped: account or run tag is invalid; preserve state.")
    if getattr(session, "region_name", None) != REGION:
        raise CleanupStopped("Cleanup stopped: boto3.Session is not configured for Tokyo; preserve state.")

    config = AWS_CONFIG
    sts = session.client("sts", region_name=REGION, config=config)
    caller = _call("AWS account verification", sts.get_caller_identity)
    if caller.get("Account") != account:
        raise CleanupStopped("Cleanup stopped: active AWS account does not match state; preserve state.")

    control = session.client("bedrock-agentcore-control", region_name=REGION, config=config)
    secrets = session.client("secretsmanager", region_name=REGION, config=config)
    functions = session.client("lambda", region_name=REGION, config=config)
    logs = session.client("logs", region_name=REGION, config=config)
    iam = session.client("iam", region_name=REGION, config=config)
    cognito = session.client("cognito-idp", region_name=REGION, config=config)
    deadline = time.monotonic() + WAIT_SECONDS
    notes: list[str] = []

    _cleanup_harness(control, state, save, deadline)
    _cleanup_target_and_gateway(control, state, save, deadline)
    _cleanup_provider(control, secrets, state, save, deadline)
    _cleanup_lambda(functions, logs, state, save, deadline)
    _cleanup_roles(iam, state, save)
    _cleanup_cognito(cognito, state, save, deadline)

    notes.append("Unidentified or non-Lambda log groups were left untouched for separate inspection.")
    return notes
