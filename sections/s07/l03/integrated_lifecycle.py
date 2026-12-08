"""Lifecycle for one exact, disposable Runtime -> Gateway -> Lambda fixture."""

from __future__ import annotations

import hashlib
import json
import re
import time
import uuid
import zipfile
from pathlib import Path

from botocore.config import Config
from botocore.exceptions import ClientError


REGION = "ap-northeast-1"
PURPOSE = "udemy5-i601"
CODE_KEY = "integrated/runtime.zip"
RUNTIME_SUFFIX = "_integrated"
CONFIG = Config(retries={"total_max_attempts": 1}, connect_timeout=10, read_timeout=20)
NOT_FOUND = {"404", "NoSuchBucket", "NoSuchBucketTagSet", "NoSuchKey", "NoSuchEntity", "ResourceNotFoundException"}
LOG_POLICY = "runtime-logs-and-identity"


def expected_runtime_name(prefix: str) -> str:
    name = prefix.replace("-", "_") + RUNTIME_SUFFIX
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,47}", name):
        raise ValueError("derived Runtime name does not meet AgentCore constraints")
    return name


def _client(session, name):
    return session.client(name, region_name=REGION, config=CONFIG)


def _get(call, **kwargs):
    try:
        return call(**kwargs)
    except ClientError as error:
        if error.response["Error"]["Code"] not in NOT_FOUND:
            raise
        return None


def _await_read(phase, read, complete, timeout=180):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = read()
        if complete(result):
            return result
        if result and result.get("status", "").endswith("FAILED"):
            raise RuntimeError(f"{phase} reached a failed state")
        time.sleep(4)
    raise RuntimeError(f"{phase} did not reach its expected state; retain private state")


def _tags(state):
    return {"Purpose": PURPOSE, "RunTag": state["tag"]}


def _bucket_ref(state):
    return {"Bucket": state["code_bucket"], "ExpectedBucketOwner": state["account"]}


def _bucket_owned(s3, state):
    current = _get(s3.get_bucket_tagging, **_bucket_ref(state))
    return current and {item["Key"]: item["Value"] for item in current["TagSet"]} == _tags(state)


def _runtime_arn(state):
    return f"arn:aws:bedrock-agentcore:{REGION}:{state['account']}:runtime/{state['runtime_id']}"


def _identity_prefix(state):
    return f"arn:aws:bedrock-agentcore:{REGION}:{state['account']}:workload-identity-directory/default/workload-identity/{state['runtime_name']}"


def _runtime_name_matches(item, state):
    runtime_id = item.get("agentRuntimeId", "")
    return (item.get("agentRuntimeName") == state["runtime_name"]
            and re.fullmatch(re.escape(state["runtime_name"]) + r"-[A-Za-z0-9]{10}", runtime_id)
            and item.get("agentRuntimeArn") == _runtime_arn({**state, "runtime_id": runtime_id}))


def _runtime_config_matches(item, ctrl, state):
    code = item.get("agentRuntimeArtifact", {}).get("codeConfiguration", {})
    return (_runtime_name_matches(item, state)
            and item.get("agentRuntimeId") == state.get("runtime_id")
            and item.get("roleArn") == state.get("runtime_role_arn")
            and ctrl.list_tags_for_resource(resourceArn=item["agentRuntimeArn"]).get("tags") == _tags(state)
            and code.get("code", {}).get("s3", {}).get("bucket") == state["code_bucket"]
            and code.get("code", {}).get("s3", {}).get("prefix") == CODE_KEY
            and code.get("runtime") == "PYTHON_3_12"
            and code.get("entryPoint") == ["main.py"]
            and item.get("environmentVariables") == state["runtime_environment"]
            and item.get("authorizerConfiguration") == state["runtime_authorizer"]
            and not item.get("workloadIdentityTemplateArn"))


def _verify_code_zip(path: Path):
    path = path.resolve(strict=True)
    digest = hashlib.sha256()
    size = path.stat().st_size
    if size <= 0 or size > 250 * 1024 * 1024:
        raise ValueError("deployment ZIP must be between 1 byte and 250 MiB")
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if names.count("main.py") != 1 or len(names) != len(set(names)):
            raise ValueError("deployment ZIP must contain one main.py and no duplicate paths")
        total = 0
        for item in archive.infolist():
            parts = Path(item.filename).parts
            if item.filename.startswith(("/", "\\")) or ".." in parts or item.is_dir():
                raise ValueError("deployment ZIP contains an unsafe member path")
            total += item.file_size
        if total > 500 * 1024 * 1024:
            raise ValueError("deployment ZIP expands beyond the bounded package size")
    return path, digest.hexdigest(), size


def _provision_bucket(s3, state, save, archive_path):
    ref = _bucket_ref(state)
    if _get(s3.head_bucket, **ref) is not None:
        raise RuntimeError("The dedicated integration code bucket name is occupied")
    state["bucket_create_attempted"] = True
    save()
    s3.create_bucket(Bucket=ref["Bucket"], CreateBucketConfiguration={"LocationConstraint": REGION})
    state["bucket_created"] = True
    save()
    s3.put_bucket_tagging(**ref, Tagging={"TagSet": [{"Key": key, "Value": value} for key, value in _tags(state).items()]})
    if not _bucket_owned(s3, state):
        raise RuntimeError("The dedicated code bucket tags could not be verified")
    block = {"BlockPublicAcls": True, "IgnorePublicAcls": True, "BlockPublicPolicy": True, "RestrictPublicBuckets": True}
    s3.put_public_access_block(**ref, PublicAccessBlockConfiguration=block)
    s3.put_bucket_encryption(**ref, ServerSideEncryptionConfiguration={"Rules": [{
        "ApplyServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"},
    }]})
    if s3.get_public_access_block(**ref)["PublicAccessBlockConfiguration"] != block:
        raise RuntimeError("S3 Block Public Access readback did not match")
    if s3.get_bucket_versioning(**ref).get("Status"):
        raise RuntimeError("The disposable code bucket must remain unversioned")
    actual_hash = hashlib.sha256(archive_path.read_bytes()).hexdigest()
    if actual_hash != state["code_zip_sha256"]:
        raise RuntimeError("The deployment ZIP changed after preflight")
    state["object_sha256"] = actual_hash
    state["object_size"] = archive_path.stat().st_size
    save()
    s3.put_object(**ref, Key=CODE_KEY, Body=archive_path.read_bytes(), ServerSideEncryption="AES256",
                  Metadata={"sha256": actual_hash}, IfNoneMatch="*")
    actual = s3.head_object(**ref, Key=CODE_KEY)
    if (actual.get("Metadata", {}).get("sha256") != actual_hash
            or actual.get("ContentLength") != state["object_size"]
            or actual.get("ServerSideEncryption") != "AES256"):
        raise RuntimeError("Uploaded code ZIP metadata or encryption differs")


def _runtime_policy(state):
    account = state["account"]
    log_group = f"arn:aws:logs:{REGION}:{account}:log-group:/aws/bedrock-agentcore/runtimes/{state['runtime_name']}-*"
    service = f"arn:aws:bedrock-agentcore:{REGION}:{account}"
    identity_pattern = _identity_prefix(state) + "*"
    return {"Version": "2012-10-17", "Statement": [
        {"Effect": "Allow", "Action": ["logs:CreateLogGroup", "logs:DescribeLogStreams", "logs:PutResourcePolicy"], "Resource": log_group},
        {"Effect": "Allow", "Action": "logs:DescribeLogGroups", "Resource": "*"},
        {"Effect": "Allow", "Action": ["logs:CreateLogStream", "logs:PutLogEvents"], "Resource": log_group + ":log-stream:*"},
        {"Effect": "Allow", "Action": "cloudwatch:PutMetricData", "Resource": "*",
         "Condition": {"StringEquals": {"cloudwatch:namespace": "bedrock-agentcore"}}},
        {"Effect": "Allow", "Action": "bedrock-agentcore:GetResourceOauth2Token",
         "Resource": [f"{service}:token-vault/default", f"{service}:workload-identity-directory/default",
                      identity_pattern, state["provider_arn"]]},
        {"Effect": "Allow", "Action": "secretsmanager:GetSecretValue", "Resource": state["provider_secret_arn"]},
    ]}


def _provision_role(iam, state, save):
    name = state["runtime_role_name"]
    if _get(iam.get_role, RoleName=name) is not None:
        raise RuntimeError("The dedicated Runtime IAM role name is occupied")
    trust = {"Version": "2012-10-17", "Statement": [{
        "Effect": "Allow", "Principal": {"Service": "bedrock-agentcore.amazonaws.com"}, "Action": "sts:AssumeRole",
        "Condition": {"StringEquals": {"aws:SourceAccount": state["account"]},
                      "ArnLike": {"aws:SourceArn": f"arn:aws:bedrock-agentcore:{REGION}:{state['account']}:runtime/{state['runtime_name']}-*"}},
    }]}
    state.update(runtime_role_trust=trust, role_create_attempted=True)
    save()
    role = iam.create_role(RoleName=name, AssumeRolePolicyDocument=json.dumps(trust),
                           Tags=[{"Key": key, "Value": value} for key, value in _tags(state).items()])["Role"]
    state["runtime_role_arn"] = role["Arn"]
    save()
    policy = _runtime_policy(state)
    state["runtime_role_policy"] = policy
    save()
    iam.put_role_policy(RoleName=name, PolicyName=LOG_POLICY, PolicyDocument=json.dumps(policy))
    observed = _await_read("Runtime inline policy", lambda: _get(iam.get_role_policy, RoleName=name, PolicyName=LOG_POLICY), bool)
    if observed.get("PolicyDocument") != policy:
        raise RuntimeError("The Runtime execution policy did not match the exact plan")
    time.sleep(30)


def _runtime_request(state):
    return {
        "agentRuntimeName": state["runtime_name"],
        "agentRuntimeArtifact": {"codeConfiguration": {
            "code": {"s3": {"bucket": state["code_bucket"], "prefix": CODE_KEY}},
            "runtime": "PYTHON_3_12", "entryPoint": ["main.py"],
        }},
        "roleArn": state["runtime_role_arn"],
        "networkConfiguration": {"networkMode": "PUBLIC"},
        "protocolConfiguration": {"serverProtocol": "HTTP"},
        "authorizerConfiguration": state["runtime_authorizer"],
        "environmentVariables": state["runtime_environment"],
        "lifecycleConfiguration": {"idleRuntimeSessionTimeout": 120, "maxLifetime": 600},
        "clientToken": str(uuid.uuid4()),
        "description": "Disposable Issue 601 fixed Identity M2M Gateway-to-Lambda integration",
        "tags": _tags(state),
    }


def provision_runtime(session, state, save, archive_path):
    path, digest, size = _verify_code_zip(Path(archive_path))
    if state.get("code_zip_sha256") and state["code_zip_sha256"] != digest:
        raise RuntimeError("The deployment ZIP differs from the previously confirmed candidate")
    state.update(code_zip_path=str(path), code_zip_sha256=digest, code_zip_size=size)
    save()
    if _client(session, "sts").get_caller_identity()["Account"] != state["account"]:
        raise RuntimeError("Selected AWS account changed")
    s3, iam, ctrl = _client(session, "s3"), _client(session, "iam"), _client(session, "bedrock-agentcore-control")
    logs = _client(session, "logs")
    log_prefix = f"/aws/bedrock-agentcore/runtimes/{state['runtime_name']}-"
    if any(page["logGroups"] for page in logs.get_paginator("describe_log_groups").paginate(logGroupNamePrefix=log_prefix)):
        raise RuntimeError("An existing log group overlaps the dedicated Runtime name")
    _provision_bucket(s3, state, save, path)
    _provision_role(iam, state, save)
    existing = [item for page in ctrl.get_paginator("list_agent_runtimes").paginate()
                for item in page.get("agentRuntimes", []) if item.get("agentRuntimeName") == state["runtime_name"]]
    if existing:
        raise RuntimeError("The dedicated Runtime name is occupied")
    request = _runtime_request(state)
    state.update(runtime_create_token=request["clientToken"], runtime_create_attempted=True)
    save()
    created = ctrl.create_agent_runtime(**request)
    state.update(runtime_id=created["agentRuntimeId"], runtime_arn=created["agentRuntimeArn"])
    save()
    ref = {"agentRuntimeId": state["runtime_id"]}
    read = lambda: _get(ctrl.get_agent_runtime, **ref)
    ready = _await_read("Integrated Runtime", read, lambda item: item and item.get("status") == "READY", timeout=360)
    identity = (ready.get("workloadIdentityDetails") or {}).get("workloadIdentityArn")
    if not _runtime_config_matches(ready, ctrl, state):
        raise RuntimeError("Runtime ownership, environment, authorizer, or code configuration differs")
    if not isinstance(identity, str) or not identity.startswith(_identity_prefix(state)):
        raise RuntimeError("The service-managed Runtime workload identity did not match the run name")
    state["runtime_workload_identity_arn"] = identity
    # Narrow the provisional run-name match to the exact ARN assigned by Runtime.
    exact_policy = _runtime_policy(state)
    state["runtime_role_policy"] = exact_policy
    save()
    iam.put_role_policy(RoleName=state["runtime_role_name"], PolicyName=LOG_POLICY,
                        PolicyDocument=json.dumps(exact_policy))
    narrowed = _await_read("Runtime exact workload identity permission",
        lambda: _get(iam.get_role_policy, RoleName=state["runtime_role_name"], PolicyName=LOG_POLICY), bool)
    if narrowed.get("PolicyDocument") != exact_policy:
        raise RuntimeError("The Runtime identity permission did not narrow to its exact ARN")
    time.sleep(14)
    save()
    endpoint = _await_read("Integrated Runtime endpoint",
        lambda: _get(ctrl.get_agent_runtime_endpoint, **ref, endpointName="DEFAULT"),
        lambda item: item and item.get("status") == "READY")
    if endpoint.get("agentRuntimeArn") != state["runtime_arn"]:
        raise RuntimeError("DEFAULT endpoint did not belong to the expected Runtime")
    save()
    print("INTEGRATED_RUNTIME_GATEWAY_LAMBDA_READY=true", flush=True)


def _runtime_matches(item, ctrl, state):
    return _runtime_config_matches(item, ctrl, state)


def _remove_runtime(control, state, save):
    runtime_id = state.get("runtime_id")
    if not runtime_id:
        if state.get("runtime_create_attempted"):
            matches = [item for page in control.get_paginator("list_agent_runtimes").paginate()
                       for item in page.get("agentRuntimes", []) if item.get("agentRuntimeName") == state["runtime_name"]]
            if matches:
                raise RuntimeError("Runtime has a live candidate without a recorded ID; preserve state")
        return
    ref = {"agentRuntimeId": runtime_id}
    runtime = _get(control.get_agent_runtime, **ref)
    if runtime is None:
        state["runtime_deleted"] = True
        return
    if not _runtime_matches(runtime, control, state):
        raise RuntimeError("Cleanup stopped at integrated Runtime ownership check")
    actual_identity = (runtime.get("workloadIdentityDetails") or {}).get("workloadIdentityArn")
    recorded_identity = state.get("runtime_workload_identity_arn")
    if not recorded_identity and isinstance(actual_identity, str) and actual_identity.startswith(_identity_prefix(state)):
        # Recover a checkpoint lost after Create/Get: only trust the identity
        # returned by this exact Runtime after its full ownership readback passed.
        state["runtime_workload_identity_arn"] = actual_identity
        save()
        recorded_identity = actual_identity
    if actual_identity != recorded_identity:
        raise RuntimeError("Cleanup stopped at service-managed Runtime identity readback")
    endpoint_ref = {**ref, "endpointName": "DEFAULT"}
    endpoint = _get(control.get_agent_runtime_endpoint, **endpoint_ref)
    if endpoint and endpoint.get("agentRuntimeArn") != state["runtime_arn"]:
        raise RuntimeError("Cleanup stopped at DEFAULT endpoint ownership check")
    endpoints = [item for page in control.get_paginator("list_agent_runtime_endpoints").paginate(**ref)
                 for item in page.get("runtimeEndpoints", [])]
    if any(item.get("name") != "DEFAULT" for item in endpoints):
        raise RuntimeError("Cleanup stopped because an unexpected Runtime endpoint is attached")
    if runtime.get("status") != "DELETING":
        control.delete_agent_runtime(**ref)
    _await_read("Runtime deletion", lambda: _get(control.get_agent_runtime, **ref), lambda item: item is None, 420)
    _await_read("DEFAULT endpoint deletion", lambda: _get(control.get_agent_runtime_endpoint, **endpoint_ref), lambda item: item is None)
    state["runtime_deleted"] = True


def _remove_identity(control, state):
    arn = state.get("runtime_workload_identity_arn")
    if not arn:
        if state.get("runtime_deleted"):
            found = []
            token = None
            while True:
                request = {"maxResults": 100}
                if token:
                    request["nextToken"] = token
                page = control.list_workload_identities(**request)
                found.extend(item for item in page.get("workloadIdentities", [])
                             if item.get("name", "").startswith(state["runtime_name"]))
                token = page.get("nextToken")
                if not token:
                    break
            if found:
                raise RuntimeError("A workload identity shares the deleted Runtime's exact name prefix; preserve state")
            state["runtime_workload_identity_absent"] = True
        return
    # The Runtime owns this service-managed identity. It is never deleted directly.
    identity_name = arn.rsplit("/", 1)[-1]
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        identity = _get(control.get_workload_identity, name=identity_name)
        if identity is None:
            state["runtime_workload_identity_absent"] = True
            return
        if identity.get("workloadIdentityArn") != arn:
            raise RuntimeError("Cleanup stopped at service-managed workload identity ARN mismatch")
        time.sleep(4)
    raise RuntimeError("Service-managed Runtime identity remained after Runtime deletion; preserve state")


def _remove_logs(logs, state):
    if not state.get("runtime_id"):
        return
    base = f"/aws/bedrock-agentcore/runtimes/{state['runtime_id']}"
    expected = {base, f"{base}-DEFAULT"}
    def groups():
        return {group["logGroupName"] for page in logs.get_paginator("describe_log_groups").paginate(logGroupNamePrefix=base)
                for group in page.get("logGroups", [])}
    observed = groups()
    if observed - expected:
        raise RuntimeError("An unowned log group shares the Runtime ID prefix")
    for name in observed:
        logs.delete_log_group(logGroupName=name)
    if groups():
        raise RuntimeError("Exact integrated Runtime log groups remain")


def _remove_role(iam, state):
    if not state.get("role_create_attempted"):
        return
    ref = {"RoleName": state["runtime_role_name"]}
    found = _get(iam.get_role, **ref)
    if found is None:
        return
    role = found["Role"]
    tags = {item["Key"]: item["Value"] for item in iam.list_role_tags(**ref).get("Tags", [])}
    if role.get("Arn") != state.get("runtime_role_arn") or tags != _tags(state):
        raise RuntimeError("Cleanup stopped at integrated Runtime role ownership check")
    policy = _get(iam.get_role_policy, **ref, PolicyName=LOG_POLICY)
    if policy and policy.get("PolicyDocument") != state.get("runtime_role_policy"):
        raise RuntimeError("Cleanup stopped at integrated Runtime role policy ownership check")
    if policy:
        iam.delete_role_policy(**ref, PolicyName=LOG_POLICY)
    if iam.list_attached_role_policies(**ref).get("AttachedPolicies") or iam.list_instance_profiles_for_role(**ref).get("InstanceProfiles"):
        raise RuntimeError("Cleanup stopped because unexpected IAM role attachments remain")
    iam.delete_role(**ref)
    _await_read("Runtime role deletion", lambda: _get(iam.get_role, **ref), lambda item: item is None)


def _remove_bucket(s3, state):
    if not state.get("bucket_create_attempted"):
        return
    ref = _bucket_ref(state)
    if _get(s3.head_bucket, **ref) is None:
        return
    if not _bucket_owned(s3, state) or s3.get_bucket_versioning(**ref).get("Status"):
        raise RuntimeError("Cleanup stopped at integration S3 ownership/versioning check")
    if _get(s3.head_object, **ref, Key=CODE_KEY) is not None:
        response = s3.get_object(**ref, Key=CODE_KEY)
        with response["Body"] as stream:
            data = stream.read(250 * 1024 * 1024 + 1)
        if len(data) > 250 * 1024 * 1024 or hashlib.sha256(data).hexdigest() != state.get("object_sha256"):
            raise RuntimeError("Cleanup stopped because the code ZIP object no longer matches")
        s3.delete_object(**ref, Key=CODE_KEY)
    if s3.list_objects_v2(**ref, MaxKeys=1).get("KeyCount") != 0:
        raise RuntimeError("The code bucket contains an object outside this run")
    s3.delete_bucket(**ref)
    _await_read("Integration S3 bucket deletion", lambda: _get(s3.head_bucket, **ref), lambda item: item is None)


def remove_runtime(session, state, save):
    if not any(state.get(key) for key in ("bucket_create_attempted", "role_create_attempted", "runtime_create_attempted")):
        return
    if _client(session, "sts").get_caller_identity().get("Account") != state["account"]:
        raise RuntimeError("Cleanup account did not match saved run")
    control = _client(session, "bedrock-agentcore-control")
    _remove_runtime(control, state, save)
    if state.get("runtime_deleted"):
        _remove_identity(control, state)
    _remove_logs(_client(session, "logs"), state)
    _remove_role(_client(session, "iam"), state)
    _remove_bucket(_client(session, "s3"), state)
    state["runtime_integrated_cleaned"] = True
    save()
    print("INTEGRATED_RUNTIME_CODE_AND_ROLE_ABSENT=true", flush=True)
