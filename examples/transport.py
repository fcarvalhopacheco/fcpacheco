"""Small JSON clients for optional terminal exercises. No setup runs at import."""

import getpass
import http.client
import importlib.util
import json
import re
import sys
import warnings
from dataclasses import dataclass
from pathlib import Path

DOWNLOADS = Path(__file__).resolve().parents[1] / "downloads"
OLLAMA = ("127.0.0.1", 11434)
MAX_BYTES = 2_000_000
CHAT_LIMITS = {"num_ctx": 4096, "num_predict": 384}


class ServiceError(Exception):
    """A failure that can be explained without printing provider or credential data."""


def lesson(name):
    """Load a generated companion from this ZIP without modifying the import path."""
    if name not in {"policy", "router", "grading"}:
        raise ValueError("Unknown exercise.")
    path = DOWNLOADS / (name + ".py")
    if not path.is_file():
        raise ServiceError(f"Missing {path.name}. Extract the complete lesson ZIP.")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@dataclass(frozen=True)
class Reply:
    text: str
    input_tokens: int | None
    output_tokens: int | None


def secret(label):
    if not sys.stdin.isatty():
        raise ServiceError("Use a private interactive terminal with hidden input.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            value = getpass.getpass(f"{label} (hidden): ")
    except (EOFError, OSError, getpass.GetPassWarning):
        raise ServiceError("Cannot read hidden input safely. Use another terminal.") from None
    check_secret(value)
    return value


def check_secret(value):
    if not value or not value.isascii() or not value.isprintable() or " " in value:
        raise ServiceError("Expected a nonempty credential with no whitespace.")


def local_name(model):
    # Allow simple library tags and one known local encoder. A model name
    # never changes the host. Also disable cloud on the Ollama service itself.
    if model == "hf.co/nomic-ai/nomic-embed-text-v1.5-GGUF:Q4_K_M":
        return model
    if (
        not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9_.-]{0,70}(:[A-Za-z0-9][A-Za-z0-9_.-]{0,27})?", model
        )
        or "cloud" in model.lower()
    ):
        raise ValueError("Select a locally installed Ollama tag, for example qwen3:4b.")
    return model


def local_connection():
    return http.client.HTTPConnection(*OLLAMA, timeout=120)


def exchange(connection, path, body, headers, *, method="POST"):
    """One bounded request, no redirects, no automatic retries, no error body in logs."""
    try:
        connection.request(method, path, body, headers)
        response = connection.getresponse()
        if response.status != 200:
            hints = {
                400: "Check the model, input and supported settings.",
                401: "Check your credential and account.",
                403: "Check access to this model or project.",
                404: "Check the model tag, installation and endpoint.",
                429: "Check your usage limit, balance and request rate before retrying.",
            }
            hint = hints.get(response.status, "Check service availability.")
            raise ServiceError(f"HTTP {response.status}. {hint}")
        raw = response.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ServiceError("Response exceeds the lesson's size limit.")
        return raw
    except TimeoutError:
        raise ServiceError("Request timed out. Check the service before retrying.") from None
    except (OSError, http.client.HTTPException):
        raise ServiceError(
            "Cannot reach the service. Check the server and connection."
        ) from None
    finally:
        connection.close()


def post(connection, path, payload, key=None):
    headers = {"Content-Type": "application/json"}
    if key is not None:
        check_secret(key)
        headers["Authorization"] = "Bearer " + key
    return parse(exchange(connection, path, json.dumps(payload, allow_nan=False), headers))


def parse(raw):
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        raise ServiceError("The service returned invalid JSON.") from None
    if not isinstance(data, dict) or data.get("error"):
        raise ServiceError("Unexpected or unsuccessful service response.")
    return data


def object_reply(text):
    """Accept one unambiguous object. Reject duplicate arguments even if values match."""

    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError("Duplicate key")
        return obj

    try:
        obj = json.loads(text, object_pairs_hook=unique)
    except (ValueError, TypeError, RecursionError):
        return None
    return obj if isinstance(obj, dict) else None


def check_local(model):
    """Refuse missing models and remote aliases before sending exercise text."""
    payload = {"model": local_name(model)}
    info = post(local_connection(), "/api/show", payload)
    if info.get("remote_model") or info.get("remote_host") or not info.get("details"):
        raise ServiceError("Ollama did not confirm a local model. Check with ollama show.")


def identity(model):
    """Check a model and retain only its immutable digest and the Ollama version."""
    check_local(model)
    name = model if ":" in model else model + ":latest"
    items = parse(exchange(local_connection(), "/api/tags", None, {}, method="GET")).get(
        "models"
    )
    version = parse(exchange(local_connection(), "/api/version", None, {}, method="GET")).get(
        "version"
    )
    if (
        not isinstance(items, list)
        or not isinstance(version, str)
        or not re.fullmatch(r"\d+\.\d+\.\d+[a-zA-Z0-9.+-]{0,30}", version)
    ):
        raise ServiceError("Cannot verify the installed model or runtime version.")
    matches = [
        row.get("digest") for row in items if isinstance(row, dict) and row.get("name") == name
    ]
    if (
        len(matches) != 1
        or not isinstance(matches[0], str)
        or not re.fullmatch(r"(?:sha256:)?[0-9a-f]{64}", matches[0])
    ):
        raise ServiceError("Use the exact installed model tag shown in ollama list.")
    return {"model": name, "digest": matches[0], "runtime": version}


def reply(text, inputs, outputs):
    if not isinstance(text, str) or not text.strip():
        raise ServiceError("No answer text. Check the model and output limit.")
    for count in (inputs, outputs):
        if count is not None and (type(count) is not int or count < 0):
            raise ServiceError("Invalid token counts.")
    return Reply(text.strip(), inputs, outputs)


def local_chat(model, prompt, *, schema=None, temperature=0, top_p=1, top_k=40):
    """Use one nonstreaming chat completion with a small, explicit context."""
    payload = {
        "model": local_name(model),
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "think": False,
        "options": {
            **CHAT_LIMITS,
            "temperature": temperature,
            "top_p": top_p,
            "top_k": top_k,
        },
    }
    if schema is not None:
        payload["format"] = schema
    data = post(local_connection(), "/api/chat", payload)
    message = data.get("message")
    if (
        not isinstance(message, dict)
        or data.get("done") is not True
        or data.get("done_reason") == "length"
    ):
        raise ServiceError("Missing or incomplete local answer. Check the output limit.")
    return reply(message.get("content"), data.get("prompt_eval_count"), data.get("eval_count"))


def public_reply(model, prompt, key, *, schema=None, effort="none"):
    """One OpenAI Responses request. Sampling controls vary across providers."""
    check_secret(key)
    payload = {
        "model": model,
        "input": prompt,
        "reasoning": {"effort": effort},
        "store": False,
        "max_output_tokens": 1024,
    }
    if schema is not None:
        payload["text"] = {
            "format": {
                "type": "json_schema",
                "name": "workshop",
                "strict": True,
                "schema": schema,
            }
        }
    connection = http.client.HTTPSConnection("api.openai.com", timeout=60)
    data = post(connection, "/v1/responses", payload, key)
    if data.get("status") != "completed":
        raise ServiceError("Incomplete response. Check the output budget and model.")
    try:
        texts = [
            item["text"]
            for message in data["output"]
            if message["type"] == "message"
            for item in message["content"]
            if item["type"] == "output_text"
        ]
        usage = data.get("usage") or {}
        if len(texts) != 1 or not isinstance(usage, dict):
            raise ServiceError("Expected one answer. Check for a refusal or format change.")
        return reply(texts[0], usage.get("input_tokens"), usage.get("output_tokens"))
    except (KeyError, TypeError):
        raise ServiceError("Unexpected Responses API format.") from None
