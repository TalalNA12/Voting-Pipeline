"""
frontend-service: Microservice 3 of Voting Pipeline Cloud
Serves the interactive Web UI and communicates with both vote-service
and results-service over HTTP. Exposes /health and Prometheus /metrics.
"""

import os
import socket
import time

import requests
from flask import Flask, jsonify, redirect, render_template, request, url_for, Response
from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST

APP_VERSION = os.getenv("APP_VERSION", "v1.0")
SERVICE_NAME = "frontend-service"
VOTE_SERVICE_URL = os.getenv("VOTE_SERVICE_URL", "http://vote-service:5001")
RESULTS_SERVICE_URL = os.getenv("RESULTS_SERVICE_URL", "http://results-service:5002")

HTTP_REQUESTS_TOTAL = Counter(
    "http_requests_total",
    "Total HTTP requests handled by the microservice",
    ["service", "method", "endpoint", "status"],
)
HTTP_REQUEST_DURATION = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency in seconds",
    ["service", "method", "endpoint"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)


def create_app(vote_service_url=None, results_service_url=None):
    app = Flask(__name__)
    app.config["VOTE_SERVICE_URL"] = (vote_service_url or VOTE_SERVICE_URL).rstrip("/")
    app.config["RESULTS_SERVICE_URL"] = (results_service_url or RESULTS_SERVICE_URL).rstrip("/")

    @app.before_request
    def start_timer():
        request._start_time = time.perf_counter()

    @app.after_request
    def record_metrics(response):
        if request.path != "/metrics" and not request.path.startswith("/static"):
            elapsed = time.perf_counter() - getattr(request, "_start_time", time.perf_counter())
            endpoint = request.url_rule.rule if request.url_rule else request.path
            HTTP_REQUESTS_TOTAL.labels(
                service=SERVICE_NAME,
                method=request.method,
                endpoint=endpoint,
                status=str(response.status_code),
            ).inc()
            HTTP_REQUEST_DURATION.labels(
                service=SERVICE_NAME,
                method=request.method,
                endpoint=endpoint,
            ).observe(elapsed)
        response.headers["X-Service-Version"] = APP_VERSION
        response.headers["X-Pod-Hostname"] = socket.gethostname()
        return response

    @app.route("/metrics", methods=["GET"])
    def metrics():
        return Response(generate_latest(), mimetype=CONTENT_TYPE_LATEST)

    @app.route("/health", methods=["GET"])
    def health():
        return (
            jsonify(
                {
                    "status": "healthy",
                    "service": SERVICE_NAME,
                    "version": APP_VERSION,
                    "hostname": socket.gethostname(),
                }
            ),
            200,
        )

    @app.route("/api/status", methods=["GET"])
    def cluster_status():
        """Aggregated status across all 3 microservices (useful for rolling update & recovery checks)."""
        statuses = {
            "frontend-service": {
                "status": "healthy",
                "version": APP_VERSION,
                "hostname": socket.gethostname(),
            }
        }
        for name, base_url in [
            ("vote-service", app.config["VOTE_SERVICE_URL"]),
            ("results-service", app.config["RESULTS_SERVICE_URL"]),
        ]:
            try:
                resp = requests.get(f"{base_url}/health", timeout=3)
                statuses[name] = resp.json()
            except Exception as exc:
                statuses[name] = {"status": "unreachable", "error": str(exc)}

        all_healthy = all(s.get("status") == "healthy" for s in statuses.values())
        return jsonify({"healthy": all_healthy, "services": statuses}), (200 if all_healthy else 503)

    @app.route("/", methods=["GET"])
    def index():
        message = request.args.get("message")
        error = request.args.get("error")
        results = []
        total_votes = 0
        total_polls = 0
        backend_version = APP_VERSION

        try:
            resp = requests.get(f"{app.config['RESULTS_SERVICE_URL']}/api/results", timeout=5)
            resp.raise_for_status()
            payload = resp.json()
            results = payload.get("results", [])
            total_votes = payload.get("total_votes", 0)
            total_polls = payload.get("total_polls", 0)
            backend_version = payload.get("version", APP_VERSION)
        except Exception as exc:
            error = f"Backend services temporarily unavailable: {exc}"

        return render_template(
            "index.html",
            results=results,
            total_votes=total_votes,
            total_polls=total_polls,
            app_version=APP_VERSION,
            backend_version=backend_version,
            hostname=socket.gethostname(),
            message=message,
            error=error,
        )

    @app.route("/vote", methods=["POST"])
    def submit_vote():
        if request.is_json:
            body = request.get_json(silent=True) or {}
            poll_id = body.get("poll_id")
            choice = body.get("choice")
            voter_id = body.get("voter_id", request.remote_addr or "api-user")
        else:
            poll_id = request.form.get("poll_id")
            choice = request.form.get("choice")
            voter_id = request.form.get("voter_id", request.remote_addr or "web-user")

        try:
            resp = requests.post(
                f"{app.config['VOTE_SERVICE_URL']}/api/votes",
                json={"poll_id": poll_id, "choice": choice, "voter_id": voter_id},
                timeout=5,
            )
            if request.is_json:
                return jsonify(resp.json()), resp.status_code

            if resp.status_code == 201:
                receipt = resp.json().get("receipt", "")
                return redirect(
                    url_for("index", message=f"Vote recorded! Receipt: {receipt}")
                )
            err = resp.json().get("error", "Vote failed")
            return redirect(url_for("index", error=err))
        except Exception as exc:
            if request.is_json:
                return jsonify({"error": str(exc)}), 502
            return redirect(url_for("index", error=f"Could not submit vote: {exc}"))

    @app.route("/polls", methods=["POST"])
    def create_poll():
        if request.is_json:
            body = request.get_json(silent=True) or {}
            question = body.get("question", "")
            option_a = body.get("option_a", "")
            option_b = body.get("option_b", "")
        else:
            question = request.form.get("question", "")
            option_a = request.form.get("option_a", "")
            option_b = request.form.get("option_b", "")

        try:
            resp = requests.post(
                f"{app.config['VOTE_SERVICE_URL']}/api/polls",
                json={"question": question, "option_a": option_a, "option_b": option_b},
                timeout=5,
            )
            if request.is_json:
                return jsonify(resp.json()), resp.status_code

            if resp.status_code == 201:
                return redirect(url_for("index", message="New poll created successfully!"))
            err = resp.json().get("error", "Poll creation failed")
            return redirect(url_for("index", error=err))
        except Exception as exc:
            if request.is_json:
                return jsonify({"error": str(exc)}), 502
            return redirect(url_for("index", error=f"Could not create poll: {exc}"))

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "5000")))
