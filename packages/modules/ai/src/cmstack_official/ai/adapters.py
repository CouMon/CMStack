"""Small protocol adapters. No vendor SDK or local model runtime."""

import json
import os
from dataclasses import dataclass
from typing import Iterator, Literal, Protocol
from urllib.parse import quote

from cmstack.outbound import OutboundError, post_json, secret


@dataclass(frozen=True)
class Completion:
    text: str
    structured: dict | list | None
    usage: dict | None
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None


class ProviderOutputError(OutboundError):
    """The provider may have billed a response whose output we cannot use."""

    def __init__(self, code, usage, counts):
        super().__init__(code)
        self.accounting = Completion("", None, usage, *counts)


@dataclass(frozen=True)
class Capabilities:
    text: bool = True
    structured: bool = True
    streaming: bool = False
    image: bool = False
    video: bool = False


@dataclass(frozen=True)
class StreamEvent:
    kind: Literal["text_delta", "completion"]
    text: str = ""
    completion: Completion | None = None


@dataclass(frozen=True)
class MediaRequest:
    kind: Literal["image", "video"]
    prompt: str
    file_ids: tuple[str, ...] = ()


class ProviderAdapter(Protocol):
    capabilities: Capabilities

    def complete(self, provider, model, prompt, max_output_tokens, schema=None) -> Completion: ...
    def stream(self, provider, model, prompt, max_output_tokens) -> Iterator[StreamEvent]: ...
    def media(self, provider, model, request: MediaRequest) -> Completion: ...


class TextAdapter:
    capabilities = Capabilities()

    def complete(self, provider, model, prompt, max_output_tokens, schema=None):
        return generate(provider, model, prompt, max_output_tokens, schema)

    def stream(self, provider, model, prompt, max_output_tokens):
        raise OutboundError("unsupported_capability")

    def media(self, provider, model, request):
        raise OutboundError("unsupported_capability")


def get_adapter(name) -> ProviderAdapter:
    if name not in {"mock", "openai_compatible", "gemini"}:
        raise OutboundError("unsupported_provider")
    return TextAdapter()


def count(value):
    return value if type(value) is int and 0 <= value <= 10**12 else None


_TYPES = {"object": dict, "array": list, "string": str, "boolean": bool,
          "integer": int, "number": (int, float), "null": type(None)}
_KEYWORDS = {"object": {"properties", "required", "additionalProperties"}, "array": {"items"}}


def validate_schema(value, schema, depth=0):
    """Check provider output against an already validated schema."""
    kind = schema["type"]
    if not isinstance(value, _TYPES[kind]) or (kind in {"number", "integer"} and isinstance(value, bool)):
        raise ValueError("Structured output type mismatch")
    if "enum" in schema and value not in schema["enum"]:
        raise ValueError("Structured output enum mismatch")
    if kind == "object":
        properties = schema.get("properties", {})
        if set(schema.get("required", [])) - set(value):
            raise ValueError("Structured output missing required properties")
        if schema.get("additionalProperties") is False and set(value) - set(properties):
            raise ValueError("Structured output has unexpected properties")
        for key, item in value.items():
            if key in properties:
                validate_schema(item, properties[key], depth + 1)
    elif kind == "array":
        if "items" not in schema:
            raise ValueError("Array schema requires items")
        for item in value:
            validate_schema(item, schema["items"], depth + 1)


def schema_sample(schema, depth=0):
    """Check every schema branch, even when an enum supplies the mock output."""
    if depth > 10 or not isinstance(schema, dict):
        raise ValueError("Invalid schema node or nesting limit exceeded")
    kind = schema.get("type")
    if not isinstance(kind, str) or kind not in _TYPES or (depth == 0 and kind not in _KEYWORDS):
        raise ValueError("Expected object or array root and supported nested types")
    if (schema.keys() - {"type", "enum", "description"} - _KEYWORDS.get(kind, set())
            or not isinstance(schema.get("description", ""), str)):
        raise ValueError("Unsupported structured schema keyword or description")
    if kind == "object":
        properties = schema.get("properties", {})
        required = schema.get("required", [])
        if (not isinstance(properties, dict) or not isinstance(required, list)
                or not all(isinstance(key, str) for key in required)
                or len(set(required)) != len(required) or set(required) - properties.keys()
                or not isinstance(schema.get("additionalProperties", True), bool)):
            raise ValueError("Invalid object schema")
        result = {key: schema_sample(item, depth + 1) for key, item in properties.items()}
    elif kind == "array":
        result = [schema_sample(schema.get("items"), depth + 1)]
    else:
        result = {"string": "mock", "integer": 1, "number": 1.0, "boolean": True, "null": None}[kind]
    if "enum" in schema:
        choices = schema["enum"]
        if not isinstance(choices, list) or not choices:
            raise ValueError("Expected a nonempty enum array")
        constraints = schema.copy()
        del constraints["enum"]
        seen = set()
        for choice in choices:
            validate_schema(choice, constraints, depth)
            key = json.dumps(choice, sort_keys=True, allow_nan=False)
            if key in seen:
                raise ValueError("Duplicate enum value")
            seen.add(key)
        result = choices[0]
    return result


def generate(provider, model, prompt, max_output_tokens, schema=None):
    sample = schema_sample(schema) if schema is not None else None
    adapter = provider.adapter
    if adapter == "mock":
        structured = sample
        # The mock returns deterministic simulated usage, explicitly labelled as simulated.
        text = json.dumps(structured) if schema else "Mock response"
        usage = {"simulated": True, "input_tokens": len(prompt.encode()), "output_tokens": 3}
        return Completion(text, structured, usage, len(prompt.encode()), 3, len(prompt.encode()) + 3)
    if os.environ.get("CM_AI_EXTERNAL_ENABLED") != "1":
        raise OutboundError("external_provider_disabled")
    key = secret(provider.credential_reference)
    if adapter == "openai_compatible":
        payload = {"model": model.name, "messages": [{"role": "user", "content": prompt}],
                   "max_tokens": max_output_tokens}
        if schema:
            payload["response_format"] = {"type": "json_schema", "json_schema": {
                "name": "response", "strict": True, "schema": schema}}
        data = post_json(provider.base_url.rstrip("/") + "/chat/completions", payload,
                         headers={"Authorization": "Bearer " + key}, timeout=provider.timeout_seconds,
                         allow_local_test=os.environ.get("CM_PROTOCOL_TEST_LOCAL") == "1")
        usage = data.get("usage")
        fields = ("prompt_tokens", "completion_tokens", "total_tokens")
    elif adapter == "gemini":
        payload = {"contents": [{"parts": [{"text": prompt}]}],
                   "generationConfig": {"maxOutputTokens": max_output_tokens}}
        if schema:
            payload["generationConfig"].update(responseMimeType="application/json", responseJsonSchema=schema)
        data = post_json(provider.base_url.rstrip("/") + "/models/" + quote(model.name, safe="") + ":generateContent",
                         payload, headers={"x-goog-api-key": key}, timeout=provider.timeout_seconds,
                         allow_local_test=os.environ.get("CM_PROTOCOL_TEST_LOCAL") == "1")
        usage = data.get("usageMetadata")
        fields = ("promptTokenCount", "candidatesTokenCount", "totalTokenCount")
    else:
        raise OutboundError("unsupported_provider")
    # Filter usage before parsing any output so failures can settle without retaining content.
    usage_fields = {*fields, "thoughtsTokenCount", "cachedContentTokenCount", "toolUsePromptTokenCount"}
    safe_usage = None
    if isinstance(usage, dict) and usage:
        safe_usage = {k: v for k, v in usage.items() if k in usage_fields and count(v) is not None}
    counts = [(safe_usage or {}).get(field) for field in fields]
    try:
        if adapter == "openai_compatible":
            output = data["choices"][0]["message"]["content"]
        else:
            parts = data["candidates"][0]["content"]["parts"]
            texts = [part["text"] for part in parts if "text" in part]
            output = "".join(texts) if texts else None
    except (KeyError, TypeError, IndexError):
        raise ProviderOutputError("invalid_provider_response", safe_usage, counts) from None
    if not isinstance(output, str):
        raise ProviderOutputError("invalid_provider_response", safe_usage, counts)
    structured = None
    if schema:
        try:
            structured = json.loads(output)
            validate_schema(structured, schema)
        except (ValueError, TypeError, RecursionError):
            raise ProviderOutputError("invalid_structured_output", safe_usage, counts) from None
    return Completion(output, structured, safe_usage, *counts)
