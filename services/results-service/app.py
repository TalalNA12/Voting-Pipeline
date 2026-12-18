"""
results-service: Microservice 2 of Voting Pipeline Cloud
Aggregates live vote tallies from PostgreSQL and fetches poll metadata
from vote-service (inter-microservice communication).
Exposes /health and Prometheus /metrics endpoints.
"""

import os
import socket
import time
from contextlib import contextmanager

import psycopg2
import requests
from psycopg2.extras import RealDictCursor
from flask import Flask, jsonify, request, Response
from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST

APP_VERSION = os.getenv("APP_VERSION", "v1.0")
SERVICE_NAME = "results-service"
VOTE_SERVICE_URL = os.getenv("VOTE_SERVICE_URL", "http://vote-service:5001")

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
RESULTS_QUERIES_TOTAL = Counter(
    "results_queries_total",
    "Total number of analytics/results queries processed",
)


def get_db_connection():
    """Create a new PostgreSQL connection using environment variables."""
    database_url = os.getenv("DATABASE_URL")
    if database_url:
        return psycopg2.connect(database_url, cursor_factory=RealDictCursor)
    return psycopg2.connect(
        host=os.getenv("POSTGRES_HOST", "postgres"),
        port=int(os.getenv("POSTGRES_PORT", "5432")),
        dbname=os.getenv("POSTGRES_DB", "votingdb"),
        user=os.getenv("POSTGRES_USER", "votinguser"),
        password=os.getenv("POSTGRES_PASSWORD", "votingpass"),
        cursor_factory=RealDictCursor,
    )


@contextmanager
def db_cursor(conn_factory=None):
    factory = conn_factory or get_db_connection
    conn = factory()
    try:
        with conn.cursor() as cur:
            yield cur
    finally:
        conn.close()


def fetch_polls_from_vote_service(vote_service_url: str):
    """Fetch active polls metadata from vote-service over HTTP."""
    resp = requests.get(f"{vote_service_url.rstrip('/')}/api/polls", timeout=5)
    resp.raise_for_status()
    payload = resp.json()
    return payload.get("polls", [])


def fetch_vote_counts(conn_factory=None):
    """Aggregate vote counts per poll_id and choice from PostgreSQL."""
    with db_cursor(conn_factory) as cur:
        cur.execute(
            """
            SELECT poll_id, choice, COUNT(*) AS cnt
            FROM votes
            GROUP BY poll_id, choice;
            """
        )
        rows = cur.fetchall()

    counts = {}
    for row in rows:
        pid = int(row["poll_id"])
        counts.setdefault(pid, {"A": 0, "B": 0})
        choice = str(row["choice"]).upper()
        if choice in ("A", "B"):
            counts[pid][choice] = int(row["cnt"])
    return counts


def build_poll_result(poll: dict, counts_for_poll: dict) -> dict:
    """Compute vote totals, percentages, and current leader for a poll."""
    votes_a = int(counts_for_poll.get("A", 0))
    votes_b = int(counts_for_poll.get("B", 0))
    total = votes_a + votes_b
    percent_a = round((votes_a / total) * 100, 1) if total > 0 else 0.0
    percent_b = round((votes_b / total) * 100, 1) if total > 0 else 0.0

    if votes_a > votes_b:
        leader = poll["option_a"]
    elif votes_b > votes_a:
        leader = poll["option_b"]
    else:
        leader = "Tie" if total > 0 else "No votes yet"

    return {
        "id": poll["id"],
        "question": poll["question"],
        "option_a": poll["option_a"],
        "option_b": poll["option_b"],
        "votes_a": votes_a,
        "votes_b": votes_b,
        "total_votes": total,
        "percent_a": percent_a,
        "percent_b": percent_b,
        "leader": leader,
    }


def create_app(conn_factory=None, vote_service_url=None):
    app = Flask(__name__)
    app.config["CONN_FACTORY"] = conn_factory
    app.config["VOTE_SERVICE_URL"] = vote_service_url or VOTE_SERVICE_URL

    @app.before_request
    def start_timer():
        request._start_time = time.perf_counter()

    @app.after_request
    def record_metrics(response):
        if request.path != "/metrics":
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
        db_ok = False
        vote_svc_ok = False
        errors = []
        try:
            with db_cursor(app.config["CONN_FACTORY"]) as cur:
                cur.execute("SELECT 1 AS ok;")
                cur.fetchone()
            db_ok = True
        except Exception as exc:
            errors.append(f"db: {exc}")

        try:
            r = requests.get(f"{app.config['VOTE_SERVICE_URL'].rstrip('/')}/health", timeout=3)
            vote_svc_ok = r.status_code == 200
        except Exception as exc:
            errors.append(f"vote-service: {exc}")

        status_code = 200 if db_ok else 503
        return (
            jsonify(
                {
                    "status": "healthy" if db_ok else "unhealthy",
                    "service": SERVICE_NAME,
                    "version": APP_VERSION,
                    "hostname": socket.gethostname(),
                    "database": "connected" if db_ok else "disconnected",
                    "vote_service": "reachable" if vote_svc_ok else "unreachable",
                    "errors": errors,
                }
            ),
            status_code,
        )

    @app.route("/api/results", methods=["GET"])
    def get_all_results():
        RESULTS_QUERIES_TOTAL.inc()
        try:
            polls = fetch_polls_from_vote_service(app.config["VOTE_SERVICE_URL"])
        except Exception as exc:
            return jsonify({"error": f"Unable to reach vote-service: {exc}"}), 502

        try:
            counts = fetch_vote_counts(app.config["CONN_FACTORY"])
        except Exception as exc:
            return jsonify({"error": f"Database query failed: {exc}"}), 503

        results = [build_poll_result(p, counts.get(int(p["id"]), {})) for p in polls]
        total_votes_all = sum(r["total_votes"] for r in results)
        return (
            jsonify(
                {
                    "results": results,
                    "total_polls": len(results),
                    "total_votes": total_votes_all,
                    "served_by": socket.gethostname(),
                    "version": APP_VERSION,
                }
            ),
            200,
        )

    @app.route("/api/results/<int:poll_id>", methods=["GET"])
    def get_single_result(poll_id):
        RESULTS_QUERIES_TOTAL.inc()
        try:
            resp = requests.get(
                f"{app.config['VOTE_SERVICE_URL'].rstrip('/')}/api/polls/{poll_id}",
                timeout=5,
            )
            if resp.status_code == 404:
                return jsonify({"error": f"Poll {poll_id} not found"}), 404
            resp.raise_for_status()
            poll = resp.json()
        except Exception as exc:
            return jsonify({"error": f"Unable to reach vote-service: {exc}"}), 502

        counts = fetch_vote_counts(app.config["CONN_FACTORY"])
        result = build_poll_result(poll, counts.get(poll_id, {}))
        return jsonify(result), 200

    @app.route("/api/summary", methods=["GET"])
    def summary():
        try:
            polls = fetch_polls_from_vote_service(app.config["VOTE_SERVICE_URL"])
            counts = fetch_vote_counts(app.config["CONN_FACTORY"])
        except Exception as exc:
            return jsonify({"error": str(exc)}), 502

        results = [build_poll_result(p, counts.get(int(p["id"]), {})) for p in polls]
        most_active = max(results, key=lambda r: r["total_votes"]) if results else None
        return (
            jsonify(
                {
                    "total_polls": len(results),
                    "total_votes": sum(r["total_votes"] for r in results),
                    "most_active_poll": most_active["question"] if most_active else None,
                    "version": APP_VERSION,
                }
            ),
            200,
        )

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "5002")))
