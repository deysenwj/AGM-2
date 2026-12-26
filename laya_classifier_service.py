import json
import math
import os
import runpy
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import laya

ROOT = Path("/workspace")
RUNNER = ROOT / "scripts/evaluation/evaluate_laya_intent_reviewed_v1.py"
MODEL = Path(
    "/hf-cache/hub/models--convaiinnovations--laya-multilingual/"
    "snapshots/d271d5625fc09acfb6e28398584275fdbec9134f"
)

MAX_BODY = 16 * 1024
MAX_MESSAGE_CHARS = 8000
INFERENCE_LOCK = threading.Lock()


def numeric(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if math.isfinite(value) else None


if not RUNNER.is_file():
    raise RuntimeError("Laya evaluation contract is missing")
if not (MODEL / "model.safetensors").is_file():
    raise RuntimeError("Laya model weights are missing")

contract = runpy.run_path(str(RUNNER), run_name="agm_laya_contract")
QUESTIONS = contract["QUESTIONS"]
MODEL_ID = contract["MODEL_ID"]

print("[Laya] Loading model from local read-only cache...", flush=True)
load_started = time.perf_counter()
AGENT = laya.load(str(MODEL), device="cpu")
print(
    json.dumps({
        "event": "ready",
        "model": MODEL_ID,
        "version": getattr(laya, "__version__", "unknown"),
        "load_seconds": round(time.perf_counter() - load_started, 3),
    }),
    flush=True,
)


def classify(message):
    started = time.perf_counter()

    # The current reviewed evaluator uses a plain string as the state.
    with INFERENCE_LOCK:
        details = laya.decide(
            AGENT,
            message,
            questions=QUESTIONS,
            return_details=True,
            lang="id",
        )

    answers = details.answers or {}
    fields = {}

    for field, question in QUESTIONS.items():
        raw = answers.get(field)
        if not isinstance(raw, dict):
            fields[field] = {"valid": False}
            continue

        if question.get("type") == "choice":
            allowed = question.get("criteria", {})
            prediction = raw.get("choice")
            if prediction not in allowed:
                prediction = None

            probabilities = raw.get("probabilities")
            if not isinstance(probabilities, dict):
                probabilities = {}

            clean_probabilities = {
                str(k): numeric(v)
                for k, v in probabilities.items()
                if numeric(v) is not None
            }

            fields[field] = {
                "valid": prediction is not None,
                "prediction": prediction,
                "confidence": numeric(raw.get("confidence")),
                "answer_confidence": numeric(raw.get("answer_confidence")),
                "probabilities": clean_probabilities,
            }
        else:
            probability = numeric(raw.get("noul"))
            fields[field] = {
                "valid": probability is not None,
                "prediction": probability >= 0.5 if probability is not None else None,
                "probability_true": probability,
                "confidence": numeric(raw.get("confidence")),
                "answer_confidence": numeric(raw.get("answer_confidence")),
            }

    return {
        "status": "ok",
        "model": MODEL_ID,
        "model_version": getattr(laya, "__version__", "unknown"),
        "input_mode": "plain_string",
        "latency_ms": round((time.perf_counter() - started) * 1000, 2),
        "fields": fields,
        "routing_authority": "shadow_only",
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "AGM-Laya-Classifier/0.1"

    def send_json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path != "/healthz":
            self.send_json(404, {"status": "not_found"})
            return

        self.send_json(200, {
            "status": "ready",
            "model": MODEL_ID,
            "model_version": getattr(laya, "__version__", "unknown"),
        })

    def do_POST(self):
        if self.path != "/classify":
            self.send_json(404, {"status": "not_found"})
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self.send_json(400, {"status": "invalid_content_length"})
            return

        if length <= 0 or length > MAX_BODY:
            self.send_json(413, {"status": "invalid_body_size"})
            return

        try:
            payload = json.loads(self.rfile.read(length))
        except Exception:
            self.send_json(400, {"status": "invalid_json"})
            return

        message = payload.get("message") if isinstance(payload, dict) else None
        if not isinstance(message, str) or not message.strip():
            self.send_json(400, {"status": "message_required"})
            return

        if len(message) > MAX_MESSAGE_CHARS:
            self.send_json(413, {"status": "message_too_long"})
            return

        try:
            result = classify(message.strip())
            self.send_json(200, result)
        except Exception as exc:
            # Never write customer text or credentials to logs.
            print(
                json.dumps({
                    "event": "classification_error",
                    "error_type": type(exc).__name__,
                }),
                flush=True,
            )
            self.send_json(503, {"status": "classification_unavailable"})

    def log_message(self, fmt, *args):
        # Log endpoint/status only; never log the customer message.
        print("[Laya HTTP] " + (fmt % args), flush=True)


host = os.environ.get("LAYA_HOST", "0.0.0.0")
port = int(os.environ.get("LAYA_PORT", "8765"))

server = ThreadingHTTPServer((host, port), Handler)
server.daemon_threads = True

print(f"[Laya] Listening on {host}:{port}", flush=True)
server.serve_forever()
