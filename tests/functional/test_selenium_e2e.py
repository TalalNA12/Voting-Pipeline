"""
End-to-End Functional Tests using Selenium WebDriver (Stage 5).
Validates user workflows across frontend-service -> vote-service -> PostgreSQL -> results-service.
"""

import os
import re

from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC

SCREENSHOT_DIR = os.getenv("SCREENSHOT_DIR", "functional-reports/screenshots")


def parse_vote_count(text: str) -> int:
    match = re.search(r"(\d+)\s+votes", text)
    assert match, f"Could not parse vote count from: {text!r}"
    return int(match.group(1))


def test_homepage_loads_with_seeded_polls(driver, app_url):
    """Verify the Voting Pipeline Cloud homepage renders with version badge & default polls."""
    driver.get(app_url)

    title = WebDriverWait(driver, 10).until(
        EC.visibility_of_element_located((By.ID, "app-title"))
    )
    assert "Voting Pipeline Cloud" in title.text

    version_badge = driver.find_element(By.ID, "version-badge")
    assert "Version:" in version_badge.text

    poll_cards = driver.find_elements(By.CSS_SELECTOR, ".poll-card")
    assert len(poll_cards) >= 2, f"Expected at least 2 seeded polls, found {len(poll_cards)}"

    # Save a baseline screenshot for report documentation
    os.makedirs(SCREENSHOT_DIR, exist_ok=True)
    driver.save_screenshot(os.path.join(SCREENSHOT_DIR, "homepage_verified.png"))


def test_cast_vote_end_to_end_updates_results(driver, app_url):
    """Click Vote Option A on Poll 1 and verify PostgreSQL persistence & live tally update."""
    driver.get(app_url)

    votes_before_text = driver.find_element(By.ID, "votes-1-A").text
    votes_before = parse_vote_count(votes_before_text)
    total_before = int(driver.find_element(By.ID, "total-votes").text)

    vote_btn = driver.find_element(By.ID, "vote-btn-1-A")
    vote_btn.click()

    flash = WebDriverWait(driver, 10).until(
        EC.visibility_of_element_located((By.ID, "flash-message"))
    )
    assert "Vote recorded!" in flash.text

    votes_after = parse_vote_count(driver.find_element(By.ID, "votes-1-A").text)
    total_after = int(driver.find_element(By.ID, "total-votes").text)

    assert votes_after == votes_before + 1
    assert total_after == total_before + 1


def test_create_new_poll_and_cast_vote(driver, app_url):
    """Create a brand-new poll via the web form, verify it renders, and cast a vote on it."""
    driver.get(app_url)

    question_text = "Which monitoring tool visualizes Prometheus metrics?"
    driver.find_element(By.ID, "question").send_keys(question_text)
    driver.find_element(By.ID, "option_a").send_keys("Grafana")
    driver.find_element(By.ID, "option_b").send_keys("Kibana")
    driver.find_element(By.ID, "create-poll-submit").click()

    flash = WebDriverWait(driver, 10).until(
        EC.visibility_of_element_located((By.ID, "flash-message"))
    )
    assert "New poll created successfully!" in flash.text

    # Locate the newly created poll card
    cards = driver.find_elements(By.CSS_SELECTOR, ".poll-card")
    matching_card = None
    for card in cards:
        if question_text in card.text:
            matching_card = card
            break
    assert matching_card is not None, "Newly created poll did not appear on the dashboard"

    poll_id = matching_card.get_attribute("data-poll-id")
    driver.find_element(By.ID, f"vote-btn-{poll_id}-A").click()

    WebDriverWait(driver, 10).until(
        EC.visibility_of_element_located((By.ID, "flash-message"))
    )
    new_votes = parse_vote_count(driver.find_element(By.ID, f"votes-{poll_id}-A").text)
    assert new_votes == 1


def test_cluster_status_and_prometheus_metrics(driver, app_url):
    """Verify aggregated microservice health endpoint and Prometheus /metrics exposition."""
    driver.get(f"{app_url}/api/status")
    body = driver.find_element(By.TAG_NAME, "body").text
    assert '"healthy": true' in body.lower() or '"healthy":true' in body.lower()
    assert "vote-service" in body
    assert "results-service" in body

    driver.get(f"{app_url}/metrics")
    metrics_body = driver.find_element(By.TAG_NAME, "body").text
    assert "http_requests_total" in metrics_body
    assert "http_request_duration_seconds" in metrics_body
