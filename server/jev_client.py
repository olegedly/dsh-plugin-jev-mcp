"""Shared client for Jev (TypeSafe System One) through an OpenCode Go subscription.

Used by the `jev` CLI and the `jev` MCP server. Keeps credential lookup and the
HTTP call in one place so both surfaces fail the same way.

Credentials: OPENCODE_GO_API_KEY in the environment, else the `refs:` block of
the DSH credential store. DSH scrubs ambient credentials from MCP servers, so
the store is the path that actually matters at runtime.
"""

import json
import os
import re
import urllib.error
import urllib.request

BASE = os.environ.get("JEV_BASE", "https://opencode.ai/inference/go").rstrip("/")
SYSTEMONE = BASE + "/systemone/v1/systemone"
USAGE_PATH = "/v1/usage"
MODELS_PATH = "/v1/models"
UA = "jev-client/1.0 (OpenCode Go)"
DEFAULT_MODEL = "jev-1.14"
QUESTION_TYPES = ("noul", "choice", "score")


class JevError(Exception):
    """Anything the caller should surface: missing key, transport, API error."""


def _credential_store():
    home = os.environ.get("DSH_HOME") or os.path.expanduser("~/.dsh")
    return os.path.join(home, ".credentials.yaml")


def api_key():
    """Env var first (handy for one-offs), then the DSH credential store."""
    for var in ("OPENCODE_GO_API_KEY", "OPENCODE_API_KEY"):
        value = os.environ.get(var)
        if value and value.strip():
            return value.strip()
    path = _credential_store()
    try:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                match = re.match(r"\s*OPENCODE_GO_API_KEY:\s*(.+?)\s*$", line)
                if match:
                    return match.group(1).strip().strip('"').strip("'")
    except OSError:
        pass
    raise JevError(
        "no API key: set OPENCODE_GO_API_KEY or add OPENCODE_GO_API_KEY to the "
        f"refs block of {path}"
    )


def request(path, payload=None, timeout=120):
    """POST a System One body, or GET a metering/models path. Returns decoded JSON."""
    url = BASE + path
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method="POST" if data else "GET")
    req.add_header("Authorization", "Bearer " + _cached_key())
    req.add_header("User-Agent", UA)
    if data:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            return json.loads(response.read().decode())
    except urllib.error.HTTPError as exc:
        body = exc.read().decode(errors="replace")
        raise JevError(f"HTTP {exc.code}: {_error_text(body)}") from None
    except urllib.error.URLError as exc:
        raise JevError(f"cannot reach {url}: {exc.reason}") from None
    except TimeoutError:
        raise JevError(f"timed out after {timeout}s: {url}") from None
    except json.JSONDecodeError as exc:
        raise JevError(f"endpoint returned non-JSON: {exc}") from None


def _error_text(body):
    """Pull the useful message out of the several error envelopes we have seen."""
    try:
        parsed = json.loads(body)
    except ValueError:
        return body[:400]
    for container in (parsed, parsed.get("error"), parsed.get("detail")):
        if isinstance(container, dict):
            for field in ("message", "error", "detail"):
                if isinstance(container.get(field), str):
                    return container[field]
    return json.dumps(parsed)[:400]


_KEY = None


def _cached_key():
    """Cache the key for the life of the process; MCP servers make many calls."""
    global _KEY
    if _KEY is None:
        _KEY = api_key()
    return _KEY


def validate_questions(questions):
    """Fail loudly on shapes the API would reject, before spending a round trip."""
    if not isinstance(questions, dict) or not questions:
        raise JevError("questions must be a non-empty object keyed by question id")
    for qid, question in questions.items():
        if not isinstance(question, dict):
            raise JevError(f"question {qid!r} must be an object")
        qtype = question.get("type")
        if qtype not in QUESTION_TYPES:
            raise JevError(
                f"question {qid!r} has type {qtype!r}; expected one of {', '.join(QUESTION_TYPES)}"
            )
        if not isinstance(question.get("instructions"), str) or not question["instructions"].strip():
            raise JevError(f"question {qid!r} needs non-empty instructions")
        criteria = question.get("criteria")
        if qtype in ("choice", "score") and criteria is None:
            raise JevError(f"question {qid!r} is a {qtype} and needs criteria")
        if qtype == "choice" and not (isinstance(criteria, dict) and len(criteria) >= 2):
            raise JevError(f"question {qid!r}: choice criteria must map at least two keys to descriptions")
        if qtype == "score" and not (isinstance(criteria, list) and len(criteria) >= 2):
            raise JevError(f"question {qid!r}: score criteria must list at least two levels")
    return questions


def decide(state, questions, model=DEFAULT_MODEL, timeout=120):
    """One System One round trip. Returns the raw response dict."""
    if state is None:
        raise JevError("state is required")
    if isinstance(state, str) and not state.strip():
        raise JevError("state is empty")
    return request(
        "/systemone/v1/systemone",
        {"model": model, "state": state, "questions": validate_questions(questions)},
        timeout=timeout,
    )


def decision_models():
    """The decision models this key's plan includes, with limits."""
    data = request("/v1/models")
    rows = data.get("data", data) if isinstance(data, dict) else data
    out = []
    for row in rows:
        if row.get("type") != "decision":
            continue
        cost = ((row.get("cost") or {}).get("text") or {}).get("input") or {}
        out.append(
            {
                "id": row.get("id"),
                "input_price_per_million": cost.get("price"),
                "context_limit": (row.get("limit") or {}).get("context"),
                "go_monthly_limit_usd": ((row.get("go") or {}).get("monthly_usage") or {}).get("go"),
                "modalities": ((row.get("modalities") or {}).get("input") or []),
            }
        )
    return out


def usage():
    """Go meters: rolling (5h), weekly, monthly."""
    return (request("/v1/usage") or {}).get("usage", {})
