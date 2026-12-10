"""Tiny OpenAI-compatible stand-in for Groq, for the local observability stack only.

Lets the stack generate realistic LLM-call, repair-loop and error telemetry
without any real API key. Behaviour is keyed off the question text:
  "(bad)"  -> first reply is invalid SQL, the repair round gets a valid one
  "(fail)" -> HTTP 500 (provider error)
  anything else -> valid SQL immediately
"""

import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

GOOD = {"sql": "SELECT Well_ID FROM Wells LIMIT 10", "reasoning": ["list well ids"]}
BAD = {"sql": "SELECT no_such_column FROM Wells"}


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        messages = body["messages"]
        question = messages[1]["content"]
        time.sleep(0.15 + 0.1 * len(messages))  # visible, non-zero latency
        if "(fail)" in question:
            self.send_response(500)
            self.end_headers()
            self.wfile.write(b"mock provider failure")
            return
        reply = BAD if "(bad)" in question and len(messages) == 2 else GOOD
        out = json.dumps({"choices": [{"message": {"content": json.dumps(reply)}}]}).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *args):
        pass


ThreadingHTTPServer(("0.0.0.0", 9000), Handler).serve_forever()
