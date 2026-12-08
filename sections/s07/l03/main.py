"""Fixed AgentCore Runtime -> Identity M2M -> Gateway -> Lambda exercise."""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any

from bedrock_agentcore import BedrockAgentCoreApp
from bedrock_agentcore.identity.auth import requires_access_token
from bedrock_agentcore.runtime import BedrockAgentCoreContext


REGION = "ap-northeast-1"
MACHINE_SCOPE = "faq/status.read"
TOOL_NAME = "updates___get_status"
MAX_RESPONSE_BYTES = 64 * 1024
TIMEOUT_SECONDS = 12
FIXTURE_MARKER = "S07_OK"


def _gateway_url() -> str:
    value = os.environ.get("GATEWAY_URL", "")
    parsed = urllib.parse.urlsplit(value)
    host = (parsed.hostname or "").lower()
    suffix = f".gateway.bedrock-agentcore.{REGION}.amazonaws.com"
    prefix = host[:-len(suffix)] if host.endswith(suffix) else ""
    if (parsed.scheme != "https" or parsed.username or parsed.password
            or parsed.port not in (None, 443) or parsed.path != "/mcp"
            or parsed.query or parsed.fragment or not prefix or "." in prefix
            or not re.fullmatch(r"[a-z0-9-]+", prefix)):
        raise ValueError("gateway_endpoint_invalid")
    return value


def _error_code(exc: BaseException) -> str:
    name = type(exc).__name__
    return name if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", name) else "RequestError"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _fixture_in(value: Any) -> bool:
    if isinstance(value, dict):
        if value.get("fixture") == FIXTURE_MARKER and value.get("synthetic") is True:
            return True
        structured = value.get("structuredContent")
        if isinstance(structured, dict) and _fixture_in(structured):
            return True
        content = value.get("content")
        if isinstance(content, list):
            for item in content:
                if isinstance(item, dict) and isinstance(item.get("text"), str):
                    try:
                        if _fixture_in(json.loads(item["text"])):
                            return True
                    except (json.JSONDecodeError, TypeError):
                        continue
        return any(_fixture_in(item) for key, item in value.items()
                   if key not in {"text", "reasoningContent", "assistant"})
    if isinstance(value, list):
        return any(_fixture_in(item) for item in value)
    return False


def _parse_mcp(body: bytes, content_type: str) -> dict[str, Any] | None:
    if len(body) > MAX_RESPONSE_BYTES:
        return None
    text = body.decode("utf-8", errors="replace")
    candidates = []
    if "text/event-stream" in content_type.lower():
        for line in text.splitlines():
            if line.startswith("data:"):
                value = line[5:].strip()
                if value and value != "[DONE]":
                    try:
                        candidates.append(json.loads(value))
                    except json.JSONDecodeError:
                        continue
    else:
        try:
            candidates.append(json.loads(text))
        except json.JSONDecodeError:
            return None
    return next((value for value in reversed(candidates) if isinstance(value, dict)), None)


def _call_gateway(url: str, access_token: str) -> dict[str, Any]:
    parsed = urllib.parse.urlsplit(url)
    if not isinstance(access_token, str) or not access_token or "\r" in access_token or "\n" in access_token:
        return {"stage": "identity", "error_code": "access_token_missing"}
    request = urllib.request.Request(
        url,
        data=json.dumps({
            "jsonrpc": "2.0",
            "id": str(uuid.uuid4()),
            "method": "tools/call",
            "params": {"name": TOOL_NAME, "arguments": {"record_id": "S07-DEMO"}},
        }, separators=(",", ":")).encode("utf-8"),
        method="POST",
        headers={
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
            "Authorization": f"Bearer {access_token}",
            "MCP-Protocol-Version": "2025-11-25",
            "Host": parsed.hostname or "",
        },
    )
    del access_token
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(request, timeout=TIMEOUT_SECONDS) as response:
            status = response.status
            envelope = _parse_mcp(response.read(MAX_RESPONSE_BYTES + 1), response.headers.get("Content-Type", ""))
    except urllib.error.HTTPError as exc:
        status = exc.code
        try:
            envelope = _parse_mcp(exc.read(MAX_RESPONSE_BYTES + 1), exc.headers.get("Content-Type", ""))
        except OSError:
            envelope = None
        exc.close()
    except Exception as exc:
        return {"stage": "gateway_transport", "error_code": _error_code(exc)}

    if envelope is None:
        return {"stage": "gateway_response", "gateway_http_status": status,
                "error_code": "unrecognized_mcp_response", "fixture_marker_observed": False}
    result = envelope.get("result")
    mcp_error = isinstance(envelope.get("error"), dict) or (isinstance(result, dict) and result.get("isError") is True)
    return {
        "stage": "gateway_result",
        "gateway_http_status": status,
        "gateway_mcp_error": bool(mcp_error),
        "fixture_marker_observed": status == 200 and not mcp_error and _fixture_in(result),
    }


@requires_access_token(
    provider_name=os.environ.get("OAUTH_PROVIDER_NAME", ""),
    scopes=[MACHINE_SCOPE],
    auth_flow="M2M",
)
def _read_status(url: str, *, access_token: str) -> dict[str, Any]:
    return _call_gateway(url, access_token)


app = BedrockAgentCoreApp()


@app.entrypoint
def invoke(_payload: Any, _context: Any = None) -> dict[str, Any]:
    # AgentCore SDK's local-auth fallback can create a local identity. A missing
    # deployed workload token is reported at this stage instead.
    workload_token = BedrockAgentCoreContext.get_workload_access_token()
    if not isinstance(workload_token, str) or not workload_token:
        return {"stage": "runtime_context", "error_code": "workload_access_token_missing"}
    try:
        url = _gateway_url()
    except ValueError:
        return {"stage": "runtime_config", "error_code": "gateway_endpoint_invalid"}
    try:
        result = _read_status(url)
    except Exception as exc:
        return {"stage": "identity_m2m", "error_code": _error_code(exc)}
    return result


if __name__ == "__main__":
    app.run()
