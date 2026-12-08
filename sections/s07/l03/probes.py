"""Bounded, redacted probes for authorized AgentCore bearer-token checks."""
from __future__ import annotations

import json
import re
import socket
import ssl
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any

REGION = "ap-northeast-1"
_TIMEOUT = 25
_MAX_BODY = 64 * 1024
_SAFE_CODE = re.compile(r"^[A-Za-z][A-Za-z0-9_.:-]{0,79}$")
_SECRET = re.compile(
    r"(?i)(bearer\s+)[A-Za-z0-9._~+/-]+=*|\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}(?:\.[A-Za-z0-9_-]*)?\b|"
    r"(access[_ -]?token|refresh[_ -]?token|client[_ -]?secret|password|authorization)(\s*[=:]\s*)[^\s,;]+"
)


def _safe_code(value: Any) -> str | None:
    if isinstance(value, str) and _SAFE_CODE.fullmatch(value):
        return value
    return None


def _safe_error(exc: BaseException) -> str:
    """Return stable exception/service identifiers, never exception text."""
    response = getattr(exc, "response", None)
    if isinstance(response, dict):
        err = response.get("Error", {})
        if isinstance(err, dict):
            code = _safe_code(err.get("Code"))
            if code:
                return code
    code = _safe_code(getattr(exc, "code", None))
    if code:
        return code
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return "Timeout"
    if isinstance(exc, ssl.SSLError):
        return "TLSFailure"
    if isinstance(exc, urllib.error.URLError):
        reason = exc.reason
        if isinstance(reason, (TimeoutError, socket.timeout)):
            return "Timeout"
        return "TransportError"
    return type(exc).__name__ if _SAFE_CODE.fullmatch(type(exc).__name__) else "RequestError"


def _gateway_host(url: str) -> str:
    parsed = urllib.parse.urlsplit(url)
    if (parsed.scheme != "https" or parsed.username or parsed.password or parsed.port not in (None, 443)
            or parsed.query or parsed.fragment or parsed.path != "/mcp"):
        raise ValueError("gateway_url must be an HTTPS AgentCore Tokyo gateway URL ending exactly in /mcp")
    host = (parsed.hostname or "").lower()
    suffix = ".gateway.bedrock-agentcore.ap-northeast-1.amazonaws.com"
    prefix = host[:-len(suffix)] if host.endswith(suffix) else ""
    if not prefix or "." in prefix or not re.fullmatch(r"[a-z0-9-]+", prefix):
        raise ValueError("gateway_url host must be an exact AgentCore gateway endpoint in Tokyo")
    return host


def _sanitize(value: Any, depth: int = 0) -> Any:
    """Bounded JSON-safe fixture echo with credentials and AWS identifiers removed."""
    if depth > 8:
        return "[truncated]"
    if isinstance(value, str):
        text = _SECRET.sub(lambda m: (m.group(1) or "") + "[REDACTED]" + (m.group(3) or ""), value)
        text = re.sub(r"\barn:(?:aws|aws-us-gov|aws-cn):[^\s,;]+", "[AWS_ARN_REDACTED]", text, flags=re.I)
        text = re.sub(r"\b\d{12}\b", "[AWS_ACCOUNT_REDACTED]", text)
        text = re.sub(r"\b[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}\b", "[ID_REDACTED]", text, flags=re.I)
        return text[:1000]
    if isinstance(value, dict):
        out = {}
        for key, item in list(value.items())[:40]:
            k = str(key)[:100]
            if re.search(r"(?i)token|secret|password|authorization|credential", k):
                out[k] = "[REDACTED]"
            else:
                out[k] = _sanitize(item, depth + 1)
        return out
    if isinstance(value, list):
        return [_sanitize(item, depth + 1) for item in value[:40]]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return "[unsupported]"


def _has_marker(obj: Any, marker: str) -> bool:
    """Match structured field names only; never scan assistant text values."""
    if isinstance(obj, dict):
        return marker in obj or any(_has_marker(v, marker) for v in obj.values())
    if isinstance(obj, list):
        return any(_has_marker(v, marker) for v in obj)
    return False


def _fixture_fields(value: Any) -> dict[str, Any]:
    """Extract only the known synthetic fixture markers from structured JSON."""
    if not isinstance(value, dict):
        return {}
    fields = {}
    if value.get("fixture") == "S07_OK":
        fields["fixture"] = "S07_OK"
    if value.get("synthetic") is True:
        fields["synthetic"] = True
    marker = value.get("test_marker")
    if isinstance(marker, str) and len(marker) <= 120:
        fields["test_marker"] = _sanitize(marker)
    return fields


def _tool_result_has_fixture(value: Any) -> bool:
    """Inspect structured toolResult fields only, excluding text/assistant content."""
    def contains_fixture(node: Any) -> bool:
        if isinstance(node, dict):
            if _fixture_fields(node):
                return True
            return any(contains_fixture(child) for child in node.values())
        if isinstance(node, list):
            return any(contains_fixture(child) for child in node)
        return False

    if isinstance(value, dict):
        if "toolResult" in value:
            return contains_fixture(value["toolResult"])
        return any(_tool_result_has_fixture(child) for key, child in value.items()
                   if key not in ("text", "reasoningContent", "assistant"))
    if isinstance(value, list):
        return any(_tool_result_has_fixture(child) for child in value)
    return False


def invoke_harness(harness_arn: str, access_token: str, prompt: str, tool_selector: str | None = None) -> dict[str, Any]:
    """Invoke one Tokyo harness request, attach bearer auth only to AWS HTTPS endpoint."""
    if not isinstance(access_token, str) or not access_token or "\r" in access_token or "\n" in access_token:
        raise ValueError("access_token must be a non-empty single-line string")
    if not isinstance(harness_arn, str) or not harness_arn.startswith("arn:aws:bedrock-agentcore:ap-northeast-1:"):
        raise ValueError("harness_arn must identify an AgentCore harness in Tokyo")
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 4000:
        raise ValueError("prompt must contain 1-4000 characters")
    if tool_selector is not None and (not isinstance(tool_selector, str) or not tool_selector or len(tool_selector) > 200):
        raise ValueError("tool_selector must be a short tool name")

    try:
        import boto3
        from botocore import UNSIGNED
        from botocore.config import Config

        cfg = Config(signature_version=UNSIGNED, connect_timeout=_TIMEOUT, read_timeout=_TIMEOUT,
                     retries={"max_attempts": 0}, proxies={})
        client = boto3.client("bedrock-agentcore", region_name=REGION, config=cfg)
        expected_host = f"bedrock-agentcore.{REGION}.amazonaws.com"

        def attach_bearer(request, **_kwargs):
            parsed = urllib.parse.urlsplit(request.url)
            if parsed.scheme != "https" or parsed.hostname != expected_host or parsed.port not in (None, 443):
                raise ValueError("Refusing to send bearer token outside the exact Tokyo AWS API endpoint")
            request.headers["Authorization"] = f"Bearer {access_token}"

        event_name = "before-send.bedrock-agentcore.InvokeHarness"
        client.meta.events.register(event_name, attach_bearer)
        kwargs: dict[str, Any] = {
            "harnessArn": harness_arn,
            "runtimeSessionId": str(uuid.uuid4()),
            "messages": [{"role": "user", "content": [{"text": prompt}]}],
            "maxTokens": 192,
            "maxIterations": 3,
            "timeoutSeconds": _TIMEOUT,
        }
        if tool_selector is not None:
            kwargs["allowedTools"] = [tool_selector]
        response = client.invoke_harness(**kwargs)
        stream = response.get("stream", [])
        saw_tool_use = saw_tool_result = fixture_marker_observed = False
        runtime_error = None
        for event in stream:
            if not isinstance(event, dict):
                continue
            start = event.get("contentBlockStart")
            if isinstance(start, dict) and isinstance(start.get("start"), dict):
                block = start["start"]
                saw_tool_use |= isinstance(block.get("toolUse"), dict)
                saw_tool_result |= isinstance(block.get("toolResult"), dict)
                fixture_marker_observed |= _tool_result_has_fixture(block)
            # Some SDK stream variants surface these structured block fields directly.
            saw_tool_use |= isinstance(event.get("toolUse"), dict)
            saw_tool_result |= isinstance(event.get("toolResult"), dict)
            fixture_marker_observed |= _tool_result_has_fixture(event)
            for key in ("runtimeClientError", "runtimeServerError", "runtimeStreamError",
                        "validationException", "throttlingException", "accessDeniedException",
                        "resourceNotFoundException", "internalServerException"):
                if key in event:
                    runtime_error = key
                    break
        status = response.get("ResponseMetadata", {}).get("HTTPStatusCode")
        return {"http_status": status if isinstance(status, int) else None,
                "error_code": runtime_error, "tool_use_observed": bool(saw_tool_use),
                "tool_result_observed": bool(saw_tool_result),
                "fixture_marker_observed": bool(fixture_marker_observed)}
    except Exception as exc:
        response = getattr(exc, "response", {})
        meta = response.get("ResponseMetadata", {}) if isinstance(response, dict) else {}
        status = meta.get("HTTPStatusCode") if isinstance(meta, dict) else None
        return {"http_status": status if isinstance(status, int) else None,
                "error_code": _safe_error(exc), "tool_use_observed": False,
                "tool_result_observed": False, "fixture_marker_observed": False}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _decode_mcp(raw: bytes, content_type: str) -> Any:
    if len(raw) > _MAX_BODY:
        raw = raw[:_MAX_BODY]
    text = raw.decode("utf-8", errors="replace")
    if "text/event-stream" in content_type.lower():
        values = []
        for line in text.splitlines():
            if line.startswith("data:"):
                data = line[5:].strip()
                if data and data != "[DONE]":
                    try:
                        values.append(json.loads(data))
                    except json.JSONDecodeError:
                        continue
        return values[-1] if values else None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


def gateway_call(gateway_url: str, access_token: str, tool_name: str, arguments: dict[str, Any], protocol: str = "2025-11-25") -> dict[str, Any]:
    """Make one direct MCP tools/call; redirects and system proxies are disabled."""
    host = _gateway_host(gateway_url)
    if not isinstance(access_token, str) or not access_token or "\r" in access_token or "\n" in access_token:
        raise ValueError("access_token must be a non-empty single-line string")
    if not isinstance(tool_name, str) or not tool_name or len(tool_name) > 200:
        raise ValueError("tool_name must be a short non-empty string")
    if not isinstance(arguments, dict):
        raise ValueError("arguments must be a JSON object")
    if protocol != "2025-11-25":
        raise ValueError("only MCP protocol 2025-11-25 is supported by this helper")
    body = json.dumps({"jsonrpc": "2.0", "id": str(uuid.uuid4()), "method": "tools/call",
                       "params": {"name": tool_name, "arguments": arguments}},
                      separators=(",", ":")).encode("utf-8")
    request = urllib.request.Request(gateway_url, data=body, method="POST", headers={
        "Accept": "application/json, text/event-stream", "Content-Type": "application/json",
        "Authorization": f"Bearer {access_token}", "MCP-Protocol-Version": protocol,
        "Host": host,
    })
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    status = None
    try:
        with opener.open(request, timeout=_TIMEOUT) as resp:
            status = resp.status
            raw = resp.read(_MAX_BODY + 1)
            parsed = _decode_mcp(raw, resp.headers.get("Content-Type", ""))
    except urllib.error.HTTPError as exc:
        status = exc.code
        try:
            raw = exc.read(_MAX_BODY + 1)
            parsed = _decode_mcp(raw, exc.headers.get("Content-Type", ""))
        except Exception:
            parsed = None
    except Exception as exc:
        return {"http_status": None, "mcp_is_error": None,
                "tool_result": None, "error_code": _safe_error(exc)}

    messages = parsed if isinstance(parsed, list) else [parsed]
    envelope = next((item for item in reversed(messages) if isinstance(item, dict)), None)
    if not isinstance(envelope, dict):
        return {"http_status": status, "mcp_is_error": None, "tool_result": None,
                "error_code": "UnrecognizedMCPResponse"}
    if isinstance(envelope.get("error"), dict):
        code = _safe_code(envelope["error"].get("code"))
        return {"http_status": status, "mcp_is_error": True, "tool_result": None,
                "error_code": code or "MCPError"}
    result = envelope.get("result")
    if not isinstance(result, dict):
        return {"http_status": status, "mcp_is_error": None, "tool_result": None,
                "error_code": "MissingMCPResult"}
    # Parse only the protocol's structuredContent or JSON text content. Arbitrary
    # provider output, IDs, ARNs, and unrelated tool content are deliberately omitted.
    fixture = _fixture_fields(result.get("structuredContent"))
    content = result.get("content")
    if not fixture and isinstance(content, list):
        for block in content[:20]:
            if not isinstance(block, dict) or block.get("type") != "text":
                continue
            text = block.get("text")
            if isinstance(text, str) and len(text) <= 4096:
                try:
                    fixture = _fixture_fields(json.loads(text))
                except json.JSONDecodeError:
                    continue
            if fixture:
                break
    safe_result = dict(fixture)
    safe_result["isError"] = result.get("isError") is True
    return {"http_status": status, "mcp_is_error": result.get("isError") is True,
            "tool_result": safe_result,
            "error_code": None}
