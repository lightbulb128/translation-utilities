"""Check whether a config.json profile actually performs native web searches.

Sends one question that cannot be answered reliably without searching and reports
whether a search really ran (``searched`` / ``TOOL-IGNORED``), which sources came
back, and how long it took. Some compatible endpoints accept ``tools`` and then
ignore it, so a successful request alone proves nothing.

Usage (from backend/):
    ..\\.venv\\Scripts\\python.exe -m app.probe_search
    ..\\.venv\\Scripts\\python.exe -m app.probe_search --model kimi-k3 --query "..."

Exit codes: 0 the profile answered, 1 no profile could be probed, 2 bad arguments.
"""

from __future__ import annotations

import argparse
import json
import sys
import time

from .llm import ResponsesProvider, available_models, load_config

DEFAULT_QUERY = (
    "What was the original Japanese title of the manga adaptation of the visual novel "
    "'Steins;Gate', and who wrote it? Answer in one short sentence."
)


def _probe(model_id: str, query: str, timeout: float, attempts: int) -> dict:
    started = time.perf_counter()
    row: dict = {"profile": model_id}
    try:
        config = load_config(model_id)
        row.update(model=config.model, webSearch=config.web_search is not None)
        provider = ResponsesProvider(config=config, timeout=timeout, attempts=attempts)
        reply = provider.respond([{"type": "input_text", "text": query}])
        used = reply.search_used
        row.update(
            ok=True,
            seconds=round(time.perf_counter() - started, 2),
            searched=used,
            ignored=row["webSearch"] and not used,
            sources=list(reply.citations),
            inputTokens=reply.input_tokens,
            outputTokens=reply.output_tokens,
            answer=reply.text.strip().replace("\n", " ")[:240],
        )
    except KeyboardInterrupt:
        raise
    except Exception as exc:  # noqa: BLE001 - one bad profile must not stop the run
        row.update(
            ok=False,
            seconds=round(time.perf_counter() - started, 2),
            error=f"{type(exc).__name__}: {exc}",
        )
    return row


def _print_row(row: dict) -> None:
    status = "ok" if row["ok"] else "ERR"
    flag = "search" if row.get("webSearch") else "plain "
    line = f"{row['profile']:<32} {flag} {status:<3} {row['seconds']:>6.2f}s"
    if row["ok"]:
        if row.get("ignored"):
            line += " TOOL-IGNORED"
        else:
            line += " searched" if row.get("searched") else " no-call "
        line += f" sources={len(row.get('sources', []))}"
    else:
        line += f"  {row['error']}"
    print(line, flush=True)
    if row["ok"] and row.get("sources"):
        for url in row["sources"][:5]:
            print(f"  - {url}", flush=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Probe native web search on LLM profiles.")
    parser.add_argument("--model", help="profile id (default: every configured profile)")
    parser.add_argument("--query", default=DEFAULT_QUERY, help="question to ask")
    parser.add_argument("--timeout", type=float, default=180.0, help="request timeout in seconds")
    parser.add_argument("--attempts", type=int, default=1, help="attempts per request (default: 1)")
    parser.add_argument("--json", dest="json_path", help="write results to this path as JSON")
    args = parser.parse_args(argv)

    every = [option.id for option in available_models()]
    if args.model:
        if args.model not in every:
            parser.error(f"unknown profile: {args.model}")
        profiles = [args.model]
    else:
        profiles = every
    if not profiles:
        parser.error("config.json has no LLM profiles")

    print(f"query: {args.query}", flush=True)
    rows = [_probe(profile, args.query, args.timeout, max(1, args.attempts)) for profile in profiles]
    for row in rows:
        _print_row(row)

    if args.json_path:
        from pathlib import Path

        target = Path(args.json_path).expanduser()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(rows, indent=2), encoding="utf-8")
        print(f"wrote {target}", flush=True)

    return 0 if any(row["ok"] for row in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
