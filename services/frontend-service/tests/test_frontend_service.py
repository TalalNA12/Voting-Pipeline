"""Unit tests for frontend-service (Stage 3: pytest)."""

import os
import sys
from unittest.mock import patch, MagicMock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import pytest
from app import create_app


@pytest.fixture
def client():
    app = create_app(
        vote_service_url="http://vote-service:5001",
        results_service_url="http://results-service:5002",
    )
    app.config["TESTING"] = True
    with app.test_client() as test_client:
        yield test_client


def test_health_endpoint(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.get_json()["service"] == "frontend-service"


@patch("app.requests.get")
def test_index_renders_polls(mock_get, client):
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "results": [
            {
                "id": 1,
                "question": "Best CI tool?",
                "option_a": "Jenkins",
                "option_b": "GitLab",
                "votes_a": 5,
                "votes_b": 2,
                "total_votes": 7,
                "percent_a": 71.4,
                "percent_b": 28.6,
                "leader": "Jenkins",
            }
        ],
        "total_votes": 7,
        "total_polls": 1,
        "version": "v1.0",
    }
    mock_get.return_value = mock_resp

    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.data.decode("utf-8")
    assert "Voting Pipeline Cloud" in html
    assert "Best CI tool?" in html
    assert "Jenkins" in html


@patch("app.requests.get")
def test_index_graceful_error_when_backend_down(mock_get, client):
    mock_get.side_effect = RuntimeError("connection refused")
    resp = client.get("/")
    assert resp.status_code == 200
    assert "Backend services temporarily unavailable" in resp.data.decode("utf-8")


@patch("app.requests.post")
def test_submit_vote_form_and_json(mock_post, client):
    mock_resp = MagicMock()
    mock_resp.status_code = 201
    mock_resp.json.return_value = {"vote_id": 10, "receipt": "abc1234567890def"}
    mock_post.return_value = mock_resp

    form_resp = client.post("/vote", data={"poll_id": "1", "choice": "A"})
    assert form_resp.status_code == 302
    assert "Vote+recorded" in form_resp.headers["Location"]

    json_resp = client.post("/vote", json={"poll_id": 1, "choice": "B"})
    assert json_resp.status_code == 201
    assert json_resp.get_json()["vote_id"] == 10


@patch("app.requests.post")
def test_create_poll_form(mock_post, client):
    mock_resp = MagicMock()
    mock_resp.status_code = 201
    mock_resp.json.return_value = {"id": 3, "question": "Cloud?"}
    mock_post.return_value = mock_resp

    resp = client.post(
        "/polls",
        data={"question": "Cloud?", "option_a": "AWS", "option_b": "Azure"},
    )
    assert resp.status_code == 302
    assert "New+poll+created" in resp.headers["Location"]


@patch("app.requests.get")
def test_cluster_status_endpoint(mock_get, client):
    healthy_resp = MagicMock()
    healthy_resp.json.return_value = {"status": "healthy", "version": "v1.0"}
    mock_get.return_value = healthy_resp

    resp = client.get("/api/status")
    assert resp.status_code == 200
    assert resp.get_json()["healthy"] is True


def test_prometheus_metrics_exposed(client):
    client.get("/health")
    resp = client.get("/metrics")
    assert resp.status_code == 200
    assert "http_requests_total" in resp.data.decode("utf-8")
