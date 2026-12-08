"""Dedicated Cognito OAuth provider and single-tool AgentCore Gateway setup."""

from __future__ import annotations

import time
import uuid
from datetime import datetime, timezone

from botocore.config import Config

from probes import _gateway_host


REGION = "ap-northeast-1"
USER_SCOPE = "faq/agent.invoke"
MACHINE_SCOPE = "faq/status.read"
TOOL_NAME = "updates___get_status"
TOOL_SELECTOR = "@faq_gateway/updates___get_status"
CONFIG = Config(retries={"total_max_attempts": 1}, connect_timeout=10, read_timeout=30)


def _client(session, name):
    return session.client(name, region_name=REGION, config=CONFIG)


def _tags(state):
    return {"Purpose": "udemy5-i601", "RunTag": state["tag"]}


def _gateway_identity_prefix(state):
    return (f"arn:aws:bedrock-agentcore:{REGION}:{state['account']}"
            f":workload-identity-directory/default/workload-identity/{state['gateway_name']}")


def _jwt(discovery_url, client_id, scope):
    return {"customJWTAuthorizer": {
        "discoveryUrl": discovery_url,
        "allowedClients": [client_id],
        "allowedScopes": [scope],
        "customClaims": [{
            "inboundTokenClaimName": "token_use",
            "inboundTokenClaimValueType": "STRING",
            "authorizingClaimMatchValue": {
                "claimMatchOperator": "EQUALS",
                "claimMatchValue": {"matchValueString": "access"},
            },
        }],
    }}


def _ready(read, label, timeout=170):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        item = read()
        status = item.get("status")
        if status == "READY":
            print(f"{label}_READY=true", flush=True)
            return item
        if status in {"FAILED", "CREATE_FAILED", "UPDATE_FAILED", "DELETING", "DELETE_FAILED"}:
            raise RuntimeError(f"{label} reached terminal status {status}")
        time.sleep(4)
    raise TimeoutError(f"{label} did not become ready within the bounded wait")


def provision_gateway(session, state, save):
    """Create only the scoped OAuth provider, one MCP Gateway and its Lambda target."""
    if _client(session, "sts").get_caller_identity().get("Account") != state["account"]:
        raise RuntimeError("Gateway setup account did not match the run")
    region = state["region"]
    account = state["account"]
    prefix = state["prefix"]
    discovery = state["issuer_url"] + "/.well-known/openid-configuration"
    tags = _tags(state)
    control = _client(session, "bedrock-agentcore-control")
    cognito = _client(session, "cognito-idp")

    state["provider_name"] = prefix + "-oauth"
    save()
    client = cognito.describe_user_pool_client(
        UserPoolId=state["pool_id"], ClientId=state["machine_client_id"]
    )["UserPoolClient"]
    if (client.get("AllowedOAuthFlows") != ["client_credentials"]
            or set(client.get("AllowedOAuthScopes", [])) != {MACHINE_SCOPE}
            or not isinstance(client.get("ClientSecret"), str)):
        raise RuntimeError("Dedicated machine OAuth client readback did not match")
    secret = client["ClientSecret"]
    provider = control.create_oauth2_credential_provider(
        name=state["provider_name"], credentialProviderVendor="CustomOauth2",
        oauth2ProviderConfigInput={"customOauth2ProviderConfig": {
            "oauthDiscovery": {"discoveryUrl": discovery},
            "clientId": state["machine_client_id"],
            "clientSecret": secret,
            "clientAuthenticationMethod": "CLIENT_SECRET_BASIC",
        }},
        tags=tags,
    )
    del secret
    secret_ref = provider.get("clientSecretArn")
    secret_arn = secret_ref.get("secretArn") if isinstance(secret_ref, dict) else secret_ref
    if (not isinstance(secret_arn, str)
            or not secret_arn.startswith(f"arn:aws:secretsmanager:{region}:{account}:secret:")
            or state["provider_name"] not in secret_arn):
        raise RuntimeError("AgentCore returned an unexpected OAuth secret ARN")
    state.update(provider_arn=provider["credentialProviderArn"], provider_secret_arn=secret_arn)
    save()
    print("DEDICATED_OAUTH_PROVIDER_CREATED=true", flush=True)

    state["gateway_name"] = prefix + "-gateway"
    save()
    gateway = control.create_gateway(
        name=state["gateway_name"], description="Disposable single-tool synthetic read-only fixture",
        clientToken=str(uuid.uuid4()), roleArn=state["gateway_role_arn"], protocolType="MCP",
        protocolConfiguration={"mcp": {"supportedVersions": ["2025-11-25", "2025-03-26"]}},
        authorizerType="CUSTOM_JWT",
        authorizerConfiguration=_jwt(discovery, state["machine_client_id"], MACHINE_SCOPE),
        tags=tags,
    )
    state.update(gateway_id=gateway["gatewayId"], gateway_arn=gateway["gatewayArn"])
    save()
    gateway = _ready(lambda: control.get_gateway(gatewayIdentifier=state["gateway_id"]), "GATEWAY")
    if (gateway.get("authorizerType") != "CUSTOM_JWT"
            or gateway.get("authorizerConfiguration") != _jwt(discovery, state["machine_client_id"], MACHINE_SCOPE)
            or gateway.get("roleArn") != state["gateway_role_arn"]):
        raise RuntimeError("Gateway authorizer or role readback did not match")
    identity = (gateway.get("workloadIdentityDetails") or {}).get("workloadIdentityArn")
    if not isinstance(identity, str) or not identity.startswith(_gateway_identity_prefix(state)):
        raise RuntimeError("Service-managed Gateway workload identity did not match its run name")
    state["gateway_workload_identity_arn"] = identity
    state["gateway_url"] = gateway.get("gatewayUrl")
    _gateway_host(state["gateway_url"])
    save()

    role = _client(session, "iam").get_role(RoleName=state["gateway_role"])["Role"]
    if role.get("Arn") != state["gateway_role_arn"] or not isinstance(role.get("CreateDate"), datetime):
        raise RuntimeError("The exact Gateway execution role could not be verified before target creation")
    age = (datetime.now(timezone.utc) - role["CreateDate"]).total_seconds()
    time.sleep(max(0, 45 - age))

    target = control.create_gateway_target(
        gatewayIdentifier=state["gateway_id"], name="updates", clientToken=str(uuid.uuid4()),
        targetConfiguration={"mcp": {"lambda": {
            "lambdaArn": state["lambda_arn"],
            "toolSchema": {"inlinePayload": [{
                "name": "get_status", "description": "Read the status of the synthetic fixture",
                "inputSchema": {"type": "object", "properties": {
                    "record_id": {"type": "string"},
                }, "required": ["record_id"]},
            }]},
        }}},
        credentialProviderConfigurations=[{"credentialProviderType": "GATEWAY_IAM_ROLE"}],
    )
    state["target_id"] = target["targetId"]
    save()
    target = _ready(lambda: control.get_gateway_target(
        gatewayIdentifier=state["gateway_id"], targetId=state["target_id"]), "GATEWAY_TARGET")
    if (target.get("name") != "updates"
            or target.get("targetConfiguration", {}).get("mcp", {}).get("lambda", {}).get("lambdaArn") != state["lambda_arn"]):
        raise RuntimeError("Gateway target readback did not match the one Lambda")
    print("EXACT_SINGLE_GATEWAY_LAMBDA_TARGET_CONFIRMED=true", flush=True)


def _list_workload_identity_names(control):
    items = []
    token = None
    while True:
        request = {"maxResults": 100}
        if token:
            request["nextToken"] = token
        page = control.list_workload_identities(**request)
        items.extend(page.get("workloadIdentities", []))
        token = page.get("nextToken")
        if not token:
            return items


def capture_gateway_identity_before_cleanup(session, state, save):
    """Read and record the managed Gateway identity before deleting its parent."""
    if not state.get("gateway_id"):
        return
    control = _client(session, "bedrock-agentcore-control")
    try:
        gateway = control.get_gateway(gatewayIdentifier=state["gateway_id"])
    except control.exceptions.ResourceNotFoundException:
        gateway = None
    if gateway is not None:
        arn = gateway.get("gatewayArn")
        if (arn != state.get("gateway_arn") or gateway.get("name") != state.get("gateway_name")
                or gateway.get("roleArn") != state.get("gateway_role_arn")
                or control.list_tags_for_resource(resourceArn=arn).get("tags") != _tags(state)):
            raise RuntimeError("Cleanup stopped at Gateway owner/configuration verification")
        actual = (gateway.get("workloadIdentityDetails") or {}).get("workloadIdentityArn")
        if actual:
            if not actual.startswith(_gateway_identity_prefix(state)):
                raise RuntimeError("Cleanup stopped at service-managed Gateway identity ARN mismatch")
            if state.get("gateway_workload_identity_arn") not in (None, actual):
                raise RuntimeError("Cleanup stopped because saved Gateway identity ARN changed")
            state["gateway_workload_identity_arn"] = actual
            save()


def verify_gateway_identity_absent(session, state, save):
    """Check service-managed identity removal after Gateway deletion; never delete it directly."""
    control = _client(session, "bedrock-agentcore-control")
    arn = state.get("gateway_workload_identity_arn")
    names = [arn.rsplit("/", 1)[-1]] if arn else None
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        if names:
            try:
                item = control.get_workload_identity(name=names[0])
            except control.exceptions.ResourceNotFoundException:
                item = None
            if item is None:
                state["gateway_workload_identity_absent"] = True
                save()
                return
            if item.get("workloadIdentityArn") != arn:
                raise RuntimeError("Cleanup stopped at Gateway workload identity ARN mismatch")
        else:
            matches = [item for item in _list_workload_identity_names(control)
                       if item.get("name", "").startswith(state["gateway_name"])]
            if not matches:
                state["gateway_workload_identity_absent"] = True
                save()
                return
            raise RuntimeError("A workload identity shares the deleted Gateway name prefix; preserve state")
        time.sleep(4)
    raise RuntimeError("Service-managed Gateway identity remained after Gateway deletion; preserve state")

