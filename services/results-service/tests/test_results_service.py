"""Unit tests for results-service (Stage 3: pytest)."""

import os
import sys
from unittest.mock import patch, MagicMock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import pytest
from app import create_app, build_poll_result


class FakeCursor:
    def __init__(self, rows):
        self.rows = rows

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        return False

    def execute(self, query, params=None):
        self._query = query

    def fetchone(self):
        return {"ok": 1}

    def fetchall(self):
        return self.rows


class FakeConnection:
    def __init__(self, rows):
        self.rows = rows

    def cursor(self):
        return FakeCursor(self.rows)

    def close(self):
        pass


@pytest.fixture
def client():
    vote_rows = [
        {"poll_id": 1, "choice": "A", "cnt": 3},
        {"poll_id": 1, "choice": "B", "cnt": 1},
    ]
    app = create_app(
        conn_factory=lambda: FakeConnection(vote_rows),
        vote_service_url="http://vote-service:5001",
    )
    app.config["TESTING"] = True
    with app.test_client() as test_client:
        yield test_client


def test_build_poll_result_percentages_and_leaders():
    poll = {"id": 1, "question": "Q?", "option_a": "K8s", "option_b": "Swarm"}

    res_a = build_poll_result(poll, {"A": 3, "B": 1})
    assert res_a["total_votes"] == 4
    assert res_a["percent_a"] == 75.0
    assert res_a["percent_b"] == 25.0
    assert res_a["leader"] == "K8s"

    res_tie = build_poll_result(poll, {"A": 2, "B": 2})
    assert res_tie["leader"] == "Tie"

    res_empty = build_poll_result(poll, {})
    assert res_empty["total_votes"] == 0
    assert res_empty["leader"] == "No votes yet"


@patch("app.requests.get")
def test_health_endpoint(mock_get, client):
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_get.return_value = mock_resp

    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["status"] == "healthy"
    assert data["vote_service"] == "reachable"


@patch("app.requests.get")
def test_get_all_results(mock_get, client):
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "polls": [
            {"id": 1, "question": "Orchestrator?", "option_a": "Kubernetes", "option_b": "Swarm"}
        ]
    }
    mock_get.return_value = mock_resp

    resp = client.get("/api/results")
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["total_polls"] == 1
    assert data["total_votes"] == 4
    assert data["results"][0]["votes_a"] == 3
    assert data["results"][0]["percent_a"] == 75.0


@patch("app.requests.get")
def test_get_results_handles_vote_service_down(mock_get, client):
    mock_get.side_effect = ConnectionError("vote-service down")
    resp = client.get("/api/results")
    assert resp.status_code == 502


@patch("app.requests.get")
def test_get_single_result_and_summary(mock_get, client):
    single_resp = MagicMock()
    single_resp.status_code = 200
    single_resp.json.return_value = {
        "id": 1,
        "question": "Orchestrator?",
        "option_a": "Kubernetes",
        "option_b": "Swarm",
    }
    mock_get.return_value = single_resp

    r1 = client.get("/api/results/1")
    assert r1.status_code == 200
    assert r1.get_json()["leader"] == "Kubernetes"

    all_resp = MagicMock()
    all_resp.status_code = 200
    all_resp.json.return_value = {
        "polls": [
            {"id": 1, "question": "Orchestrator?", "option_a": "Kubernetes", "option_b": "Swarm"}
        ]
    }
    mock_get.return_value = all_resp
    r_sum = client.get("/api/summary")
    assert r_sum.status_code == 200
    assert r_sum.get_json()["total_votes"] == 4


def test_prometheus_metrics_exposed(client):
    resp = client.get("/metrics")
    assert resp.status_code == 200
    assert "results_queries_total" in resp.data.decode("utf-8")
