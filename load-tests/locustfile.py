"""
Stage 7c: Locust Load Testing Script for Voting Pipeline Cloud.
Simulates concurrent users browsing the web UI, checking live results,
and casting votes (which trigger CPU-bound voter receipt hashing in vote-service
to exercise Kubernetes HPA horizontal autoscaling).
"""

import random
import uuid
from locust import HttpUser, task, between


class VotingCloudUser(HttpUser):
    # Short wait time so higher user counts generate meaningful CPU & RPS load
    wait_time = between(0.2, 0.8)

    @task(5)
    def cast_vote(self):
        """Primary workload: submit a vote via frontend-service -> vote-service -> PostgreSQL."""
        poll_id = random.choice([1, 2])
        choice = random.choice(["A", "B"])
        payload = {
            "poll_id": poll_id,
            "choice": choice,
            "voter_id": f"locust-{uuid.uuid4().hex[:10]}",
        }
        with self.client.post(
            "/vote",
            json=payload,
            headers={"Accept": "application/json"},
            name="POST /vote (JSON)",
            catch_response=True,
        ) as resp:
            if resp.status_code != 201:
                resp.failure(f"Expected 201, got {resp.status_code}: {resp.text[:120]}")

    @task(3)
    def view_homepage(self):
        """Read workload: render homepage (frontend -> results-service -> vote-service + PostgreSQL)."""
        with self.client.get("/", name="GET / (Dashboard)", catch_response=True) as resp:
            if resp.status_code != 200 or "Voting Pipeline Cloud" not in resp.text:
                resp.failure(f"Unexpected homepage status: {resp.status_code}")

    @task(1)
    def check_cluster_status(self):
        """Health check across all 3 microservices."""
        with self.client.get("/api/status", name="GET /api/status", catch_response=True) as resp:
            if resp.status_code != 200:
                resp.failure(f"Cluster status degraded: {resp.status_code}")
