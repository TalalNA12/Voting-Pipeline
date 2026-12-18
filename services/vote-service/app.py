"""
vote-service: Microservice 1 of Voting Pipeline Cloud
Handles poll creation, poll listing, and vote submission backed by PostgreSQL.
Exposes /health and Prometheus /metrics endpoints.
"""

import hashlib
import os
import socket
import time
from contextlib import contextmanager

import psycopg2
from psycopg2.extras import RealDictCursor
from flask import Flask, jsonify, request, Response
from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST

APP_VERSION = os.getenv("APP_VERSION", "v1.0")
SERVICE_NAME = "vote-service"
VOTE_HASH_ITERATIONS = int(os.getenv("VOTE_HASH_ITERATIONS", "15000"))

# Prometheus application metrics (Stage 7b-iv: response time & request throughput)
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
VOTES_CAST_TOTAL = Counter(
    "votes_cast_total",
    "Total number of votes recorded",
    ["poll_id", "choice"],
)
POLLS_CREATED_TOTAL = Counter(
    "polls_created_total",
    "Total number of polls created",
)

DEFAULT_POLLS = [
    (
        "Which container orchestrator do you prefer for cloud workloads?",
        "Kubernetes",
        "Docker Swarm",
    ),
    (
        "Which observability stack fits microservices best?",
        "Prometheus + Grafana",
        "ELK Stack",
    ),
]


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
    """Context manager that yields a DB cursor and handles commit/rollback."""
    factory = conn_factory or get_db_connection
    conn = factory()
    try:
        with conn.cursor() as cur:
            yield cur
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(conn_factory=None, retries=10, delay=2):
    """Initialize PostgreSQL tables and seed default polls if empty."""
    last_err = None
    for attempt in range(retries):
        try:
            with db_cursor(conn_factory) as cur:
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS polls (
                        id SERIAL PRIMARY KEY,
                        question TEXT NOT NULL,
                        option_a TEXT NOT NULL,
                        option_b TEXT NOT NULL,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    );
                    """
                )
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS votes (
                        id SERIAL PRIMARY KEY,
                        poll_id INTEGER NOT NULL REFERENCES polls(id) ON DELETE CASCADE,
                        choice VARCHAR(1) NOT NULL CHECK (choice IN ('A', 'B')),
                        voter_hash VARCHAR(64) NOT NULL,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    );
                    """
                )
                cur.execute("SELECT COUNT(*) AS cnt FROM polls;")
                row = cur.fetchone()
                if row and row["cnt"] == 0:
                    for question, opt_a, opt_b in DEFAULT_POLLS:
                        cur.execute(
                            "INSERT INTO polls (question, option_a, option_b) VALUES (%s, %s, %s);",
                            (question, opt_a, opt_b),
                        )
            return True
        except Exception as exc:
            last_err = exc
            if attempt < retries - 1:
                time.sleep(delay)
    raise RuntimeError(f"Failed to initialize database after {retries} attempts: {last_err}")


def compute_voter_hash(voter_id: str, poll_id: int, iterations: int = None) -> str:
    """
    Generate a tamper-evident SHA-256 voter receipt digest.
    Provides realistic CPU work during vote processing so Kubernetes HPA
    can scale pods based on actual CPU load under Locust stress tests.
    """
    iters = VOTE_HASH_ITERATIONS if iterations is None else iterations
    raw = f"{voter_id}:{poll_id}".encode("utf-8")
    salt = f"voting-pipeline-cloud-{poll_id}".encode("utf-8")
    digest = hashlib.pbkdf2_hmac("sha256", raw, salt, max(1, iters))
    return digest.hex()


def create_app(conn_factory=None, auto_init_db=True):
    app = Flask(__name__)
    app.config["CONN_FACTORY"] = conn_factory
    app.config["DB_INITIALIZED"] = False

    def ensure_db():
        if not app.config["DB_INITIALIZED"]:
            init_db(app.config["CONN_FACTORY"], retries=5, delay=1)
            app.config["DB_INITIALIZED"] = True

    if auto_init_db:
        try:
            init_db(app.config["CONN_FACTORY"], retries=1, delay=0)
            app.config["DB_INITIALIZED"] = True
        except Exception:
            # Allow pod to start and retry lazily while Postgres is warming up
            pass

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
        try:
            ensure_db()
            with db_cursor(app.config["CONN_FACTORY"]) as cur:
                cur.execute("SELECT 1 AS ok;")
                cur.fetchone()
            return (
                jsonify(
                    {
                        "status": "healthy",
                        "service": SERVICE_NAME,
                        "version": APP_VERSION,
                        "hostname": socket.gethostname(),
                        "database": "connected",
                    }
                ),
                200,
            )
        except Exception as exc:
            return (
                jsonify(
                    {
                        "status": "unhealthy",
                        "service": SERVICE_NAME,
                        "version": APP_VERSION,
                        "hostname": socket.gethostname(),
                        "error": str(exc),
                    }
                ),
                503,
            )

    @app.route("/api/polls", methods=["GET"])
    def list_polls():
        ensure_db()
        with db_cursor(app.config["CONN_FACTORY"]) as cur:
            cur.execute(
                "SELECT id, question, option_a, option_b, created_at FROM polls ORDER BY id ASC;"
            )
            polls = cur.fetchall()
        serialized = [
            {
                "id": p["id"],
                "question": p["question"],
                "option_a": p["option_a"],
                "option_b": p["option_b"],
                "created_at": str(p["created_at"]),
            }
            for p in polls
        ]
        return jsonify({"polls": serialized, "count": len(serialized)}), 200

    @app.route("/api/polls/<int:poll_id>", methods=["GET"])
    def get_poll(poll_id):
        ensure_db()
        with db_cursor(app.config["CONN_FACTORY"]) as cur:
            cur.execute(
                "SELECT id, question, option_a, option_b, created_at FROM polls WHERE id = %s;",
                (poll_id,),
            )
            poll = cur.fetchone()
        if not poll:
            return jsonify({"error": f"Poll {poll_id} not found"}), 404
        return (
            jsonify(
                {
                    "id": poll["id"],
                    "question": poll["question"],
                    "option_a": poll["option_a"],
                    "option_b": poll["option_b"],
                    "created_at": str(poll["created_at"]),
                }
            ),
            200,
        )

    @app.route("/api/polls", methods=["POST"])
    def create_poll():
        ensure_db()
        data = request.get_json(silent=True) or {}
        question = (data.get("question") or "").strip()
        option_a = (data.get("option_a") or "").strip()
        option_b = (data.get("option_b") or "").strip()

        if not question or not option_a or not option_b:
            return (
                jsonify({"error": "question, option_a, and option_b are required"}),
                400,
            )
        if option_a.lower() == option_b.lower():
            return jsonify({"error": "option_a and option_b must be distinct"}), 400

        with db_cursor(app.config["CONN_FACTORY"]) as cur:
            cur.execute(
                """
                INSERT INTO polls (question, option_a, option_b)
                VALUES (%s, %s, %s)
                RETURNING id, question, option_a, option_b, created_at;
                """,
                (question, option_a, option_b),
            )
            created = cur.fetchone()

        POLLS_CREATED_TOTAL.inc()
        return (
            jsonify(
                {
                    "id": created["id"],
                    "question": created["question"],
                    "option_a": created["option_a"],
                    "option_b": created["option_b"],
                    "created_at": str(created["created_at"]),
                }
            ),
            201,
        )

    @app.route("/api/votes", methods=["POST"])
    def cast_vote():
        ensure_db()
        data = request.get_json(silent=True) or {}
        poll_id = data.get("poll_id")
        choice = (data.get("choice") or "").strip().upper()
        voter_id = str(data.get("voter_id") or request.remote_addr or "anonymous")

        if poll_id is None or not str(poll_id).isdigit():
            return jsonify({"error": "A valid numeric poll_id is required"}), 400
        poll_id = int(poll_id)

        if choice not in ("A", "B"):
            return jsonify({"error": "choice must be 'A' or 'B'"}), 400

        voter_hash = compute_voter_hash(voter_id, poll_id)

        with db_cursor(app.config["CONN_FACTORY"]) as cur:
            cur.execute("SELECT id FROM polls WHERE id = %s;", (poll_id,))
            if not cur.fetchone():
                return jsonify({"error": f"Poll {poll_id} not found"}), 404

            cur.execute(
                """
                INSERT INTO votes (poll_id, choice, voter_hash)
                VALUES (%s, %s, %s)
                RETURNING id, poll_id, choice, voter_hash, created_at;
                """,
                (poll_id, choice, voter_hash),
            )
            vote = cur.fetchone()

        VOTES_CAST_TOTAL.labels(poll_id=str(poll_id), choice=choice).inc()
        return (
            jsonify(
                {
                    "vote_id": vote["id"],
                    "poll_id": vote["poll_id"],
                    "choice": vote["choice"],
                    "receipt": vote["voter_hash"][:16],
                    "served_by": socket.gethostname(),
                    "version": APP_VERSION,
                }
            ),
            201,
        )

    return app


app = create_app(auto_init_db=os.getenv("AUTO_INIT_DB", "true").lower() == "true")

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "5001")))
