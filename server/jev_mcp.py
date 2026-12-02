#!/usr/bin/env python3
"""jev — MCP server exposing Jev (TypeSafe System One) decision models.

Jev is not a chat model. It answers typed questions about a `state` with typed
answers (yes-probability, choice, score) instead of generating text, which makes
it fast and cheap for routing, screening, triage and judging.

Transport: stdio, newline-delimited JSON-RPC 2.0. stdout carries protocol
messages only; diagnostics go to stderr.
"""

import json
import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import jev_client  # noqa: E402

SERVER_INFO = {"name": "jev", "version": "1.0.0"}
SUPPORTED_PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")

QUESTION_SCHEMA = {
    "type": "object",
    "description": "One question, keyed by the id you choose. The answer returns under the same id.",
    "properties": {
        "type": {"type": "string", "enum": ["noul", "choice", "score"]},
        "instructions": {
            "type": "string",
            "description": "The question to ask. One judgement per question.",
        },
        "criteria": {
            "description": (
                "noul: optional {true, false} descriptions of what counts. "
                "choice: required object mapping each option key to a description. "
                "score: required ordered array of level labels, low to high."
            )
        },
    },
    "required": ["type", "instructions"],
}

TOOLS = [
    {
        "name": "decide",
        "description": (
            "Ask Jev for a structured decision about a piece of text or a JSON state. "
            "Cheaper and more repeatable than reasoning with a chat model when the answer "
            "is a yes/no, one of a fixed set of options, or a position on a rubric.\n\n"
            "Returns, for each question id:\n"
            "  noul  -> `noul`: probability the answer is YES (0..1). NOT a boolean - you threshold it.\n"
            "  choice-> `choice` (the winning key), `confidence`, `probabilities` per key.\n"
            "  score -> `score`: position along your rubric, which may fall BETWEEN levels "
            "(probability-weighted mean of level indices), plus `probabilities` and `confidence`.\n\n"
            "Two failure modes worth designing around:\n"
            "1. It force-fits. Given a state that fits no option, it still picks one - sometimes at "
            "confidence 1.0. For `choice`, add an explicit escape-hatch option "
            "(e.g. out_of_scope: 'None of the above').\n"
            "2. It is near-deterministic, not exact: identical calls vary by a few points, so a "
            "genuine 50/50 can flip. Decide on probabilities, not on a single coin-flip call.\n\n"
            "Prefer several questions in ONE call over several calls: they are answered in parallel."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "state": {
                    "type": "string",
                    "description": (
                        "What to judge: a message, a document, a log line, a code diff, or a JSON "
                        "object serialized as a string. Max 64k tokens."
                    ),
                },
                "questions": {
                    "type": "object",
                    "description": "Map of question id -> question. Ids are yours; they are not sent to the model.",
                    "additionalProperties": QUESTION_SCHEMA,
                },
                "model": {
                    "type": "string",
                    "description": (
                        "Optional. Default jev-1.14. Alternatives: gemini-decision-1 (text, images, "
                        "audio, video, PDF), gpt-6-luna-decision (text, images)."
                    ),
                },
            },
            "required": ["state", "questions"],
        },
    },
    {
        "name": "usage",
        "description": (
            "Check how much of the OpenCode Go allowance is spent (rolling 5-hour, weekly, "
            "monthly meters). Useful before a batch of decision calls, or when requests start "
            "failing with rate-limit errors."
        ),
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "models",
        "description": (
            "List the decision models this OpenCode Go plan includes, with input price, context "
            "limit and monthly Go allowance. Use it to confirm a model id before passing one to "
            "jev_decide; model ids outside the plan fail with a clear error."
        ),
        "inputSchema": {"type": "object", "properties": {}},
    },
]


# ── tool implementations ─────────────────────────────────────────────────────
def tool_decide(args):
    state = args.get("state")
    questions = args.get("questions")
    model = args.get("model") or jev_client.DEFAULT_MODEL
    response = jev_client.decide(state, questions, model=model)
    answers = response.get("answers", {})
    usage = response.get("usage", {})
    oc = usage.get("opencode", {})

    # A short human line first, then the machine-readable block: an agent reads
    # either, and a human reading the transcript is not left with raw JSON.
    lines = []
    for qid, answer in answers.items():
        kind = answer.get("type")
        if kind == "noul":
            p = answer.get("noul", 0.0)
            lines.append(f"{qid}: {'yes' if p >= 0.5 else 'no'} (p(yes)={p:.3f})")
        elif kind == "choice":
            conf = answer.get("confidence")
            tail = f", conf={conf:.2f}" if isinstance(conf, (int, float)) else ""
            lines.append(f"{qid}: {answer.get('choice')}{tail}")
        else:
            score = answer.get("score")
            conf = answer.get("confidence")
            tail = f", conf={conf:.2f}" if isinstance(conf, (int, float)) else ""
            lines.append(f"{qid}: score={score}{tail}")
    summary = "\n".join(lines)
    cost = oc.get("list_cost")
    footer = f"model={response.get('model')} list_cost=${cost:.6f}" if isinstance(cost, (int, float)) else ""
    text = summary + (f"\n({footer})" if footer else "") + "\n\n" + json.dumps(response, indent=2)
    return {"content": [{"type": "text", "text": text}], "structuredContent": response}


def tool_usage(_args):
    meters = jev_client.usage()
    keep = {k: v for k, v in meters.items() if k in ("rolling", "weekly", "monthly")}
    lines = [
        f"{name}: {m.get('percent')}% used, {m.get('status')}, resets {m.get('resetsAt')}"
        for name, m in keep.items()
    ]
    return {
        "content": [{"type": "text", "text": "\n".join(lines) or "no meters returned"}],
        "structuredContent": meters,
    }


def tool_models(_args):
    rows = jev_client.decision_models()
    lines = [
        f"{r['id']}: ${r['input_price_per_million']}/M input, context {r['context_limit']}, "
        f"Go limit ${r['go_monthly_limit_usd']}/month, input {', '.join(r['modalities'])}"
        for r in rows
    ]
    return {
        "content": [{"type": "text", "text": "\n".join(lines) or "no decision models returned"}],
        "structuredContent": rows,
    }


HANDLERS = {"decide": tool_decide, "usage": tool_usage, "models": tool_models}


# ── JSON-RPC plumbing ────────────────────────────────────────────────────────
def reply(msg_id, result):
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def error(msg_id, code, message, data=None):
    body = {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}
    if data is not None:
        body["error"]["data"] = data
    return body


def handle(message):
    method = message.get("method")
    msg_id = message.get("id")
    params = message.get("params") or {}

    # Notifications carry no id and must never be answered.
    if msg_id is None and method:
        return None

    if method == "initialize":
        requested = params.get("protocolVersion")
        version = requested if requested in SUPPORTED_PROTOCOLS else SUPPORTED_PROTOCOLS[-1]
        return reply(
            msg_id,
            {
                "protocolVersion": version,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": SERVER_INFO,
                "instructions": (
                    "Jev returns typed decisions, not text. Use noul for yes/no, choice for "
                    "routing, score for severity. Always give choice an escape-hatch option."
                ),
            },
        )
    if method == "ping":
        return reply(msg_id, {})
    if method == "tools/list":
        return reply(msg_id, {"tools": TOOLS})
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        handler = HANDLERS.get(name)
        if handler is None:
            return error(msg_id, -32602, f"unknown tool: {name}")
        try:
            return reply(msg_id, handler(args))
        except jev_client.JevError as exc:
            # Tool-level failure: report it in-band so the agent can react.
            return reply(msg_id, {"content": [{"type": "text", "text": str(exc)}], "isError": True})
        except Exception as exc:  # noqa: BLE001 - a bad call must not kill the server
            traceback.print_exc(file=sys.stderr)
            return reply(
                msg_id,
                {"content": [{"type": "text", "text": f"{type(exc).__name__}: {exc}"}], "isError": True},
            )
    if method in ("resources/list", "prompts/list"):
        key = "resources" if method == "resources/list" else "prompts"
        return reply(msg_id, {key: []})
    if method is None:
        return error(msg_id, -32600, "missing method")
    return error(msg_id, -32601, f"method not found: {method}")


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except ValueError:
            sys.stdout.write(json.dumps(error(None, -32700, "parse error")) + "\n")
            sys.stdout.flush()
            continue
        for batch in (message if isinstance(message, list) else [message]):
            try:
                response = handle(batch)
            except Exception as exc:  # noqa: BLE001
                traceback.print_exc(file=sys.stderr)
                response = error(batch.get("id"), -32603, f"internal error: {exc}")
            if response is not None:
                sys.stdout.write(json.dumps(response) + "\n")
                sys.stdout.flush()


if __name__ == "__main__":
    main()
