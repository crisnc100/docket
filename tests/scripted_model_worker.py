"""The beta worker with a scripted Anthropic Messages API on its own loopback, for browser
tests whose uploads need model answers: an upload's answers are never recorded, so replay
has none. Classify answers "lease"; choose answers the first unit it lists.

Run in the worker's image as `python -m tests.scripted_model_worker`. The Anthropic SDK reads
ANTHROPIC_BASE_URL when the transport is made, so the worker's real gateway, budget and reply
reader all run; only the HTTP answer is scripted."""

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Messages(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        properties = body["output_config"]["format"]["schema"]["properties"]
        answer = (
            {"category": "lease"}
            if "category" in properties
            else {"record_id": properties["record_id"]["enum"][0]}
        )
        reply = json.dumps(
            {
                "id": "msg_scripted",
                "type": "message",
                "role": "assistant",
                "model": body["model"],
                "content": [{"type": "text", "text": json.dumps(answer)}],
                "stop_reason": "end_turn",
                "stop_sequence": None,
                "usage": {"input_tokens": 100, "output_tokens": 10},
            }
        ).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(reply)))
        self.end_headers()
        self.wfile.write(reply)

    def log_message(self, format, *args):
        # The default writes every request line to stderr, which the worker's logs would carry.
        pass


def main() -> None:
    server = ThreadingHTTPServer(("127.0.0.1", 0), Messages)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    os.environ["ANTHROPIC_BASE_URL"] = f"http://127.0.0.1:{server.server_port}"
    from docket.worker import main as run_worker

    run_worker()


if __name__ == "__main__":
    main()
