"""Tiny OpenAI-compatible stand-in for Groq, for the local observability stack only.

Lets the stack generate realistic LLM-call, repair-loop and error telemetry
without any real API key. /generate behaviour is keyed off the question text:
  "(bad)"  -> first reply is invalid SQL, the repair round gets a valid one
  "(fail)" -> HTTP 500 (provider error)
  anything else -> valid SQL immediately

Story prompts (system prompt mentions "SQL instructor") get a valid lesson, and
their behaviour is switched at runtime so queue demos need no restart:
  POST /mode {"mode": "ok"}    normal replies
  POST /mode {"mode": "slow"}  sleep ~20s first (time to kill a worker mid-job)
  POST /mode {"mode": "fail"}  HTTP 500 (drives retries, then the DLQ)
  GET  /mode                   current mode
"""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

GOOD = {"sql": "SELECT Well_ID FROM Wells LIMIT 10", "reasoning": ["list well ids"]}
BAD = {"sql": "SELECT no_such_column FROM Wells"}

MODES = {"ok", "slow", "fail"}
SLOW_SECONDS = 20
_mode = "ok"
_mode_lock = threading.Lock()

# Solutions are valid DuckDB over the real schema (Wells.Well_ID exists).
_SOLUTION = "SELECT Well_ID FROM Wells LIMIT 10"


def _step(n: int) -> dict:
    return {
        "context": f"Step {n}: the survey crew needs a list of wells.",
        "task": f"List ten well ids (step {n}).",
        "hint": "Select Well_ID from the Wells table and limit the rows.",
        "solution": _SOLUTION,
        "explanation": {
            "overview": "Reads one column and keeps ten rows.",
            "steps": [
                {
                    "sql": "SELECT Well_ID FROM Wells",
                    "explanation": "Pick the id column.",
                    "key_concept": "SELECT",
                },
                {"sql": "LIMIT 10", "explanation": "Keep ten rows.", "key_concept": "LIMIT"},
            ],
        },
    }


def story_reply(multi: bool) -> dict:
    # difficulty, elements and skills are filled in by the API, so they are omitted.
    if not multi:
        return {
            "title": "The Missing Well Log",
            "context": "A mock story for the local stack.",
            "steps": [_step(1), _step(2)],
        }
    chapter = {
        "title": "Chapter",
        "introduction": "What this chapter covers.",
        "learning_objectives": ["select columns", "limit rows"],
        "steps": [_step(1)],
        "conclusion": "Wrap-up.",
    }
    return {
        "title": "The Groundwater Saga",
        "overall_context": "A mock saga for the local stack.",
        "chapters": [{**chapter, "title": "Chapter 1"}, {**chapter, "title": "Chapter 2"}],
    }


class Handler(BaseHTTPRequestHandler):
    def _send_json(self, code: int, payload: dict) -> None:
        out = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def do_GET(self):
        if self.path == "/mode":
            with _mode_lock:
                self._send_json(200, {"mode": _mode})
        else:
            self._send_json(404, {"error": "not found"})

    def do_POST(self):
        global _mode
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        if self.path == "/mode":
            if body.get("mode") not in MODES:
                self._send_json(422, {"error": f"mode must be one of {sorted(MODES)}"})
                return
            with _mode_lock:
                _mode = body["mode"]
            self._send_json(200, {"mode": _mode})
            return

        messages = body["messages"]
        if "SQL instructor" in messages[0]["content"]:
            self._story(messages)
            return

        question = messages[1]["content"]
        time.sleep(0.15 + 0.1 * len(messages))  # visible, non-zero latency
        if "(fail)" in question:
            self.send_response(500)
            self.end_headers()
            self.wfile.write(b"mock provider failure")
            return
        reply = BAD if "(bad)" in question and len(messages) == 2 else GOOD
        self._send_json(200, {"choices": [{"message": {"content": json.dumps(reply)}}]})

    def _story(self, messages):
        with _mode_lock:
            mode = _mode
        if mode == "slow":
            time.sleep(SLOW_SECONDS)
        else:
            time.sleep(0.3)
        if mode == "fail":
            self.send_response(500)
            self.end_headers()
            self.wfile.write(b"mock story failure")
            return
        multi = "multi-chapter" in messages[1]["content"]
        reply = story_reply(multi)
        self._send_json(200, {"choices": [{"message": {"content": json.dumps(reply)}}]})

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 9000), Handler).serve_forever()
