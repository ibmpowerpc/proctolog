from __future__ import annotations

import json
import os
from pathlib import Path
import signal
import subprocess

from .config import Config
from .openai_client import APIError


def run_opencode(config: Config, prompt: str, images: list[Path]) -> dict:
    command = [
        "opencode", "run", "--archived", "--format", "json",
        "--model", config.opencode_model,
    ]
    for image in images:
        command.extend(["--file", str(image.resolve())])
    command.extend(["--", f"{config.system_prompt}\n\n{prompt}"])
    env = dict(os.environ, OPENCODE_CONFIG_CONTENT=json.dumps({"permission": {"*": "deny"}}))

    def stop(signum, frame):
        raise SystemExit(128 + signum)

    previous = signal.signal(signal.SIGTERM, stop)
    try:
        process = subprocess.Popen(
            command, env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            start_new_session=True,
        )
        try:
            stdout, stderr = process.communicate(timeout=config.request_timeout_seconds)
        except subprocess.TimeoutExpired as error:
            raise APIError("OpenCode request timed out") from error
        finally:
            if process.poll() is None:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.communicate()
    except FileNotFoundError as error:
        raise APIError("OpenCode executable was not found in PATH") from error
    finally:
        signal.signal(signal.SIGTERM, previous)

    parts = []
    session_id = None
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        session_id = event.get("sessionID", session_id)
        if event.get("type") == "error":
            raise APIError(f"OpenCode: {event.get('error')}")
        if event.get("type") == "text":
            parts.append(event.get("part", {}).get("text", ""))
    answer = "\n".join(parts).strip()
    if process.returncode or not answer:
        raise APIError(f"OpenCode returned no answer (exit {process.returncode}): {stderr.strip()}")
    return {"id": session_id, "output_text": answer}
