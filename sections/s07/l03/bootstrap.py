"""Create isolated Cognito and synthetic Lambda fixtures for Issue 601.

This module performs no work on import. Call bootstrap only after the caller has
verified the supplied boto3 session/account/region and authorized the live run.
"""
from __future__ import annotations

import json
import secrets
import string
import time
import zipfile
from datetime import datetime, timezone
from io import BytesIO
from typing import Any, Callable

REGION = "ap-northeast-1"
_TAG_KEY = "RunTag"
_PURPOSE = "udemy5-i601"
_DOMAIN_WAIT_SECONDS = 120
_DOMAIN_POLL_SECONDS = 5
_ROLE_WAIT_SECONDS = 30
_ROLE_POLL_SECONDS = 2


def _remember(state: dict[str, Any], save: Callable[[], Any], **values: str) -> None:
    state.update(values)
    save()


def _safe_name(value: str, label: str, max_len: int) -> str:
    if not isinstance(value, str) or not value or len(value) > max_len:
        raise ValueError(f"{label} must be 1-{max_len} characters")
    if not all(ch.islower() or ch.isdigit() or ch == "-" for ch in value):
        raise ValueError(f"{label} must contain only lowercase letters, digits, and hyphens")
    return value


def _tags(run_tag: str) -> dict[str, str]:
    return {"Purpose": _PURPOSE, _TAG_KEY: run_tag}


def _zip_lambda() -> bytes:
    source = (
        "def handler(event, context):\n"
        "    return {'fixture': 'S07_OK', 'synthetic': True}\n"
    )
    out = BytesIO()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("handler.py", source)
    return out.getvalue()


def _collision_checks(session: Any, state: dict[str, Any], names: dict[str, str]) -> None:
    """Fail closed if a unique name already exists; never adopt or reuse it."""
    cognito = session.client("cognito-idp", region_name=REGION)
    iam = session.client("iam", region_name=REGION)
    lam = session.client("lambda", region_name=REGION)

    pools = cognito.list_user_pools(MaxResults=60).get("UserPools", [])
    if any(p.get("Name") == names["pool_name"] for p in pools):
        raise RuntimeError("Cognito pool name collision; choose a fresh prefix")
    try:
        domain = cognito.describe_user_pool_domain(Domain=names["domain_prefix"]).get("DomainDescription", {})
        if domain:
            raise RuntimeError("Cognito domain prefix collision; choose a fresh prefix")
    except cognito.exceptions.ResourceNotFoundException:
        pass
    try:
        iam.get_role(RoleName=names["lambda_role"])
        raise RuntimeError("Lambda role name collision; choose a fresh prefix")
    except iam.exceptions.NoSuchEntityException:
        pass
    try:
        iam.get_role(RoleName=names["gateway_role"])
        raise RuntimeError("Gateway role name collision; choose a fresh prefix")
    except iam.exceptions.NoSuchEntityException:
        pass
    try:
        lam.get_function(FunctionName=names["lambda_name"])
        raise RuntimeError("Lambda name collision; choose a fresh prefix")
    except lam.exceptions.ResourceNotFoundException:
        pass
    if any(key in state and state[key] for key in (
        "pool_id", "domain_prefix", "domain_host", "issuer_url", "user_client_id",
        "machine_client_id", "fixture_username", "lambda_role", "lambda_role_arn",
        "lambda_name", "lambda_arn", "gateway_role", "gateway_role_arn", "gateway_policy",
    )):
        raise RuntimeError("bootstrap state already contains resources; refusing to reuse them")


def _wait_for_domain(cognito: Any, pool_id: str, domain_prefix: str) -> None:
    deadline = time.monotonic() + _DOMAIN_WAIT_SECONDS
    while time.monotonic() < deadline:
        desc = cognito.describe_user_pool_domain(Domain=domain_prefix).get("DomainDescription", {})
        status = desc.get("Status")
        owner = desc.get("UserPoolId")
        if owner and owner != pool_id:
            raise RuntimeError("Cognito domain ownership does not match the newly created pool")
        if status == "ACTIVE" and owner == pool_id:
            return
        if status in ("FAILED", "DELETING"):
            raise RuntimeError(f"Cognito domain entered terminal status {status}")
        time.sleep(min(_DOMAIN_POLL_SECONDS, max(0, deadline - time.monotonic())))
    raise TimeoutError("Cognito domain did not become ACTIVE within the bounded wait")


def _wait_for_role(iam: Any, role_name: str) -> dict[str, Any]:
    deadline = time.monotonic() + _ROLE_WAIT_SECONDS
    while time.monotonic() < deadline:
        try:
            return iam.get_role(RoleName=role_name)["Role"]
        except iam.exceptions.NoSuchEntityException:
            time.sleep(min(_ROLE_POLL_SECONDS, max(0, deadline - time.monotonic())))
    raise TimeoutError("IAM role was not visible within the bounded wait")


def bootstrap(session: Any, state: dict[str, Any], save: Callable[[], Any]) -> tuple[str, str]:
    """Create one uniquely named Cognito/Lambda fixture; return user credentials only.

    All resource identifiers are checkpointed to `state` immediately after the
    corresponding successful service create. Password is never put in state or
    emitted. Caller must securely retain the returned tuple only in memory.
    """
    if not isinstance(state, dict) or not callable(save):
        raise TypeError("state must be a dict and save must be callable")
    if state.get("region") != REGION:
        raise ValueError("state region must be ap-northeast-1")
    account = state.get("account")
    if not isinstance(account, str) or len(account) != 12 or not account.isdigit():
        raise ValueError("state account must be the exact 12-digit account ID")
    prefix = _safe_name(state.get("prefix", ""), "prefix", 45)
    if not prefix.startswith("u5-cog-s07-l03-i601-"):
        raise ValueError("prefix must start with u5-cog-s07-l03-i601-")
    run_tag = _safe_name(state.get("tag", ""), "tag", 64)

    identity = session.client("sts", region_name=REGION).get_caller_identity()
    if identity.get("Account") != account:
        raise ValueError("verified boto3 session account does not match state.account")
    cognito = session.client("cognito-idp", region_name=REGION)
    iam = session.client("iam")
    lam = session.client("lambda", region_name=REGION)

    names = {
        "pool_name": f"{prefix}-pool"[:128],
        "domain_prefix": prefix,
        "lambda_role": f"{prefix}-lambda-role"[:64],
        "gateway_role": f"{prefix}-gateway-role"[:64],
        "lambda_name": f"{prefix}-fixture"[:64],
    }
    if len(names["domain_prefix"]) > 63:
        raise ValueError("domain prefix exceeds Cognito's 63-character limit")
    _collision_checks(session, state, names)

    pool = cognito.create_user_pool(
        PoolName=names["pool_name"],
        Policies={"PasswordPolicy": {"MinimumLength": 12, "RequireUppercase": True,
                                     "RequireLowercase": True, "RequireNumbers": True,
                                     "RequireSymbols": True, "TemporaryPasswordValidityDays": 1}},
        MfaConfiguration="OFF",
        DeletionProtection="INACTIVE",
        UserPoolTier="LITE",
        IssuerConfiguration={"Type": "ORIGINAL"},
        UserPoolTags=_tags(run_tag),
    )["UserPool"]
    pool_id = pool["Id"]
    if not pool_id.startswith(f"ap-northeast-1_{account}_"):
        # AWS currently returns a region-prefixed pool ID; fail closed on mismatch.
        if not pool_id.startswith("ap-northeast-1_"):
            raise RuntimeError("new Cognito pool ID did not match Tokyo")
    issuer = f"https://cognito-idp.{REGION}.amazonaws.com/{pool_id}"
    domain_host = f"{prefix}.auth.{REGION}.amazoncognito.com"
    _remember(state, save, pool_id=pool_id, issuer_url=issuer)
    pool_check = cognito.describe_user_pool(UserPoolId=pool_id)["UserPool"]
    if (pool_check.get("UserPoolTier") != "LITE"
            or pool_check.get("IssuerConfiguration", {}).get("Type") != "ORIGINAL"
            or pool_check.get("UserPoolTags", {}).get("RunTag") != run_tag):
        raise RuntimeError("Cognito dedicated pool tier, issuer, or ownership did not match the plan")
    print("COGNITO_LITE_ORIGINAL_READBACK=true", flush=True)

    cognito.create_resource_server(
        UserPoolId=pool_id,
        Identifier="faq",
        Name="S07 synthetic fixture API",
        Scopes=[{"ScopeName": "agent.invoke", "ScopeDescription": "Invoke the synthetic fixture"},
                {"ScopeName": "status.read", "ScopeDescription": "Read synthetic fixture status"}],
    )

    cognito.create_user_pool_domain(Domain=prefix, UserPoolId=pool_id, ManagedLoginVersion=1)
    _remember(state, save, domain_prefix=prefix, domain_host=domain_host)
    _wait_for_domain(cognito, pool_id, prefix)

    user_client = cognito.create_user_pool_client(
        UserPoolId=pool_id,
        ClientName=f"{prefix}-pkce"[:128],
        GenerateSecret=False,
        AllowedOAuthFlowsUserPoolClient=True,
        AllowedOAuthFlows=["code"],
        AllowedOAuthScopes=["openid", "faq/agent.invoke"],
        CallbackURLs=["http://localhost:8765/callback"],
        LogoutURLs=["http://localhost:8765/callback"],
        SupportedIdentityProviders=["COGNITO"],
        ExplicitAuthFlows=["ALLOW_USER_SRP_AUTH", "ALLOW_REFRESH_TOKEN_AUTH"],
        PreventUserExistenceErrors="ENABLED",
        EnableTokenRevocation=True,
    )["UserPoolClient"]
    user_client_id = user_client["ClientId"]
    _remember(state, save, user_client_id=user_client_id)

    machine_client = cognito.create_user_pool_client(
        UserPoolId=pool_id,
        ClientName=f"{prefix}-machine"[:128],
        GenerateSecret=True,
        AllowedOAuthFlowsUserPoolClient=True,
        AllowedOAuthFlows=["client_credentials"],
        AllowedOAuthScopes=["faq/status.read"],
        SupportedIdentityProviders=["COGNITO"],
        PreventUserExistenceErrors="ENABLED",
        EnableTokenRevocation=True,
    )["UserPoolClient"]
    machine_client_id = machine_client["ClientId"]
    machine_secret = machine_client["ClientSecret"]
    _remember(state, save, machine_client_id=machine_client_id)

    username = f"{prefix}-learner"
    alphabet = string.ascii_letters + string.digits + "!@#$%^&*()-_=+"
    password = "".join(secrets.choice(alphabet) for _ in range(28))
    cognito.admin_create_user(UserPoolId=pool_id, Username=username,
                              MessageAction="SUPPRESS", UserAttributes=[])
    _remember(state, save, fixture_username=username)
    cognito.admin_set_user_password(UserPoolId=pool_id, Username=username,
                                   Password=password, Permanent=True)

    lambda_trust = {"Version": "2012-10-17", "Statement": [{"Effect": "Allow",
        "Principal": {"Service": "lambda.amazonaws.com"}, "Action": "sts:AssumeRole"}]}
    lambda_role = iam.create_role(RoleName=names["lambda_role"], AssumeRolePolicyDocument=json.dumps(lambda_trust),
                                  Description=_PURPOSE, Tags=[{"Key": k, "Value": v} for k, v in _tags(run_tag).items()])["Role"]
    lambda_role_arn = lambda_role["Arn"]
    _remember(state, save, lambda_role=names["lambda_role"], lambda_role_arn=lambda_role_arn)
    del machine_secret
    complete_lambda_and_gateway_role(session, state, save)
    return username, password


def complete_lambda_and_gateway_role(session: Any, state: dict[str, Any], save: Callable[[], Any]) -> None:
    """Continue from the owned Cognito and Lambda-role checkpoint."""
    account = state["account"]
    prefix = state["prefix"]
    run_tag = state["tag"]
    iam = session.client("iam", region_name=REGION)
    lam = session.client("lambda", region_name=REGION)
    cognito = session.client("cognito-idp", region_name=REGION)
    if (session.client("sts", region_name=REGION).get_caller_identity().get("Account") != account
            or state["region"] != REGION or state["lambda_role"] != prefix + "-lambda-role"):
        raise RuntimeError("Lambda checkpoint does not match the dedicated account and run")
    pool = cognito.describe_user_pool(UserPoolId=state["pool_id"])["UserPool"]
    if (pool.get("Name") != prefix + "-pool" or pool.get("UserPoolTier") != "LITE"
            or pool.get("IssuerConfiguration", {}).get("Type") != "ORIGINAL"
            or any(pool.get("UserPoolTags", {}).get(key) != value for key, value in _tags(run_tag).items())):
        raise RuntimeError("Cognito checkpoint does not match the dedicated Lite run")
    role = _wait_for_role(iam, state["lambda_role"])
    role_tags = {tag["Key"]: tag["Value"] for tag in iam.list_role_tags(RoleName=state["lambda_role"]).get("Tags", [])}
    if (role.get("Arn") != state["lambda_role_arn"]
            or any(role_tags.get(key) != value for key, value in _tags(run_tag).items())):
        raise RuntimeError("Lambda execution role did not match the dedicated run")
    created = role.get("CreateDate")
    if isinstance(created, datetime):
        age = (datetime.now(timezone.utc) - created).total_seconds()
        time.sleep(max(0, 30 - age))

    name = prefix + "-fixture"
    try:
        found = lam.get_function(FunctionName=name)
    except lam.exceptions.ResourceNotFoundException:
        found = None
    if found is None:
        try:
            function = lam.create_function(
                FunctionName=name, Runtime="python3.12", Role=role["Arn"],
                Handler="handler.handler", Code={"ZipFile": _zip_lambda()},
                Description="Issue 601 deterministic synthetic status fixture",
                Timeout=3, MemorySize=128, Publish=False, Tags=_tags(run_tag),
            )
        except lam.exceptions.InvalidParameterValueException as exc:
            reason = exc.response.get("Error", {}).get("Message", "").lower()
            if "role" in reason and "assum" in reason:
                raise RuntimeError("LAMBDA_EXECUTION_ROLE_NOT_ASSUMABLE") from None
            raise
        lambda_arn = function["FunctionArn"]
    else:
        cfg = found.get("Configuration", {})
        if (cfg.get("Role") != role["Arn"] or cfg.get("FunctionName") != name
                or any(found.get("Tags", {}).get(key) != value for key, value in _tags(run_tag).items())):
            raise RuntimeError("Existing Lambda does not match the dedicated run")
        lambda_arn = cfg["FunctionArn"]
    _remember(state, save, lambda_name=name, lambda_arn=lambda_arn)
    lam.get_waiter("function_active_v2").wait(FunctionName=name, WaiterConfig={"Delay":5,"MaxAttempts":18})
    print("DEDICATED_LAMBDA_ACTIVE=true", flush=True)

    gateway_trust = {"Version": "2012-10-17", "Statement": [{"Effect": "Allow",
        "Principal": {"Service": "bedrock-agentcore.amazonaws.com"},
        "Action": "sts:AssumeRole", "Condition": {"StringEquals": {"aws:SourceAccount": account},
        "ArnLike": {"aws:SourceArn": f"arn:aws:bedrock-agentcore:{REGION}:{account}:gateway/*"}}}]}
    role_name = prefix + "-gateway-role"
    try:
        gateway_role = iam.get_role(RoleName=role_name)["Role"]
    except iam.exceptions.NoSuchEntityException:
        gateway_role = iam.create_role(RoleName=role_name,
            AssumeRolePolicyDocument=json.dumps(gateway_trust), Description=_PURPOSE,
            Tags=[{"Key": k, "Value": v} for k, v in _tags(run_tag).items()])["Role"]
    gateway_tags = {tag["Key"]: tag["Value"] for tag in iam.list_role_tags(RoleName=role_name).get("Tags", [])}
    if any(gateway_tags.get(k) != v for k, v in _tags(run_tag).items()):
        raise RuntimeError("Gateway role did not match the dedicated run")
    gateway_role_arn = gateway_role["Arn"]
    _remember(state, save, gateway_role=role_name, gateway_role_arn=gateway_role_arn)

    policy_name = f"{prefix}-invoke-fixture"[:128]
    policy = {"Version": "2012-10-17", "Statement": [{"Effect": "Allow",
        "Action": "lambda:InvokeFunction", "Resource": lambda_arn}]}
    _remember(state, save, gateway_policy=policy_name)
    iam.put_role_policy(RoleName=role_name, PolicyName=policy_name,
                        PolicyDocument=json.dumps(policy, separators=(",", ":")))
