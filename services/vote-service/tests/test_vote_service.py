"""Unit tests for vote-service (Stage 3: pytest)."""

import os
import sys

os.environ["AUTO_INIT_DB"] = "false"
os.environ["VOTE_HASH_ITERATIONS"] = "100"

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import pytest
from app import create_app, compute_voter_hash


class FakeCursor:
    def __init__(self, state):
        self.state = state
        self._result = None
        self._results = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        return False

    def execute(self, query, params=None):
        q = " ".join(query.strip().split()).upper()
        if q.startswith("SELECT 1"):
            self._result = {"ok": 1}
        elif q.startswith("CREATE TABLE"):
            self._result = None
        elif q.startswith("SELECT COUNT(*) AS CNT FROM POLLS"):
            self._result = {"cnt": len(self.state["polls"])}
        elif q.startswith("SELECT ID, QUESTION, OPTION_A, OPTION_B, CREATED_AT FROM POLLS ORDER BY"):
            self._results = list(self.state["polls"])
        elif q.startswith("SELECT ID, QUESTION, OPTION_A, OPTION_B, CREATED_AT FROM POLLS WHERE ID"):
            pid = params[0]
            self._result = next((p for p in self.state["polls"] if p["id"] == pid), None)
        elif q.startswith("SELECT ID FROM POLLS WHERE ID"):
            pid = params[0]
            found = next((p for p in self.state["polls"] if p["id"] == pid), None)
            self._result = {"id": found["id"]} if found else None
        elif q.startswith("INSERT INTO POLLS"):
            new_id = max((p["id"] for p in self.state["polls"]), default=0) + 1
            poll = {
                "id": new_id,
                "question": params[0],
                "option_a": params[1],
                "option_b": params[2],
                "created_at": "2026-01-01 00:00:00",
            }
            self.state["polls"].append(poll)
            self._result = poll
        elif q.startswith("INSERT INTO VOTES"):
            new_id = len(self.state["votes"]) + 1
            vote = {
                "id": new_id,
                "poll_id": params[0],
                "choice": params[1],
                "voter_hash": params[2],
                "created_at": "2026-01-01 00:00:00",
            }
            self.state["votes"].append(vote)
            self._result = vote

    def fetchone(self):
        return self._result

    def fetchall(self):
        return self._results


class FakeConnection:
    def __init__(self, state):
        self.state = state
        self.committed = False

    def cursor(self):
        return FakeCursor(self.state)

    def commit(self):
        self.committed = True

    def rollback(self):
        pass

    def close(self):
        pass


@pytest.fixture
def client():
    state = {
        "polls": [
            {
                "id": 1,
                "question": "Best orchestrator?",
                "option_a": "Kubernetes",
                "option_b": "Swarm",
                "created_at": "2026-01-01 00:00:00",
            }
        ],
        "votes": [],
    }
    app = create_app(conn_factory=lambda: FakeConnection(state), auto_init_db=False)
    app.config["TESTING"] = True
    app.config["DB_INITIALIZED"] = True
    with app.test_client() as test_client:
        yield test_client, state


def test_health_endpoint(client):
    c, _ = client
    resp = c.get("/health")
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["status"] == "healthy"
    assert data["service"] == "vote-service"
    assert data["database"] == "connected"


def test_health_endpoint_db_failure():
    def broken_conn():
        raise RuntimeError("DB unreachable")

    app = create_app(conn_factory=broken_conn, auto_init_db=False)
    app.config["DB_INITIALIZED"] = True
    with app.test_client() as c:
        resp = c.get("/health")
        assert resp.status_code == 503
        assert resp.get_json()["status"] == "unhealthy"


def test_list_polls(client):
    c, _ = client
    resp = c.get("/api/polls")
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["count"] == 1
    assert data["polls"][0]["option_a"] == "Kubernetes"


def test_get_single_poll_and_404(client):
    c, _ = client
    assert c.get("/api/polls/1").status_code == 200
    assert c.get("/api/polls/999").status_code == 404


def test_create_poll_success_and_validation(client):
    c, state = client
    resp = c.post(
        "/api/polls",
        json={"question": "Preferred CI?", "option_a": "Jenkins", "option_b": "GitHub Actions"},
    )
    assert resp.status_code == 201
    assert resp.get_json()["id"] == 2
    assert len(state["polls"]) == 2

    bad_missing = c.post("/api/polls", json={"question": "Missing options"})
    assert bad_missing.status_code == 400

    bad_same = c.post(
        "/api/polls",
        json={"question": "Duplicate?", "option_a": "Same", "option_b": "same"},
    )
    assert bad_same.status_code == 400


def test_cast_vote_success_and_validation(client):
    c, state = client
    resp = c.post("/api/votes", json={"poll_id": 1, "choice": "A", "voter_id": "user-42"})
    assert resp.status_code == 201
    payload = resp.get_json()
    assert payload["poll_id"] == 1
    assert payload["choice"] == "A"
    assert len(payload["receipt"]) == 16
    assert len(state["votes"]) == 1

    assert c.post("/api/votes", json={"poll_id": 1, "choice": "Z"}).status_code == 400
    assert c.post("/api/votes", json={"poll_id": "abc", "choice": "A"}).status_code == 400
    assert c.post("/api/votes", json={"poll_id": 999, "choice": "B"}).status_code == 404


def test_voter_hash_deterministic():
    h1 = compute_voter_hash("alice", 1, iterations=10)
    h2 = compute_voter_hash("alice", 1, iterations=10)
    h3 = compute_voter_hash("bob", 1, iterations=10)
    assert h1 == h2
    assert h1 != h3
    assert len(h1) == 64


def test_prometheus_metrics_exposed(client):
    c, _ = client
    c.get("/api/polls")
    resp = c.get("/metrics")
    assert resp.status_code == 200
    body = resp.data.decode("utf-8")
    assert "http_requests_total" in body
    assert "http_request_duration_seconds" in body
