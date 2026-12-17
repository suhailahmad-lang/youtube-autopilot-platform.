from datetime import datetime, timezone

from app import research_automation


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


class FakeClient:
    def __init__(self, timeout):
        assert timeout == 25.0
        self.calls = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def get(self, url, params):
        self.calls.append((url, params))
        if url == research_automation.SEARCH_URL:
            return FakeResponse({"items": [{
                "id": {"videoId": "evidence-1"},
                "snippet": {
                    "title": "Recent niche explainer",
                    "channelTitle": "Public creator",
                    "publishedAt": datetime.now(timezone.utc).isoformat(),
                },
            }]})
        return FakeResponse({"items": [{
            "id": "evidence-1",
            "statistics": {"viewCount": "1200", "likeCount": "80", "commentCount": "12"},
        }]})


def test_scheduled_research_returns_source_linked_evidence(monkeypatch):
    client = FakeClient(timeout=25.0)
    monkeypatch.setattr(research_automation.httpx, "Client", lambda timeout: client)

    evidence = research_automation.fetch_scheduled_topic_evidence(
        "science education", "test-api-key", limit=5
    )

    assert len(evidence) == 1
    assert evidence[0]["video_id"] == "evidence-1"
    assert evidence[0]["source_url"] == "https://www.youtube.com/watch?v=evidence-1"
    assert evidence[0]["views"] == 1200
    assert evidence[0]["views_per_day"] > 0
    assert client.calls[0][1]["q"] == "science education"
    assert client.calls[0][1]["safeSearch"] == "moderate"
    assert client.calls[1][1]["id"] == "evidence-1"


def test_scheduled_research_fails_closed_on_provider_error(monkeypatch):
    class BrokenClient(FakeClient):
        def get(self, url, params):
            raise research_automation.httpx.TimeoutException("timeout")

    monkeypatch.setattr(research_automation.httpx, "Client", BrokenClient)
    try:
        research_automation.fetch_scheduled_topic_evidence("science", "secret")
    except RuntimeError as exc:
        assert str(exc) == "Scheduled YouTube topic research failed"
    else:
        raise AssertionError("provider timeout must be surfaced as a retryable worker error")


def test_paused_automation_releases_its_worker_lease():
    from types import SimpleNamespace
    from app.automation_worker import _release_paused_schedule_lease

    schedule = SimpleNamespace(enabled=False, lease_expires_at=datetime.now(timezone.utc))
    assert _release_paused_schedule_lease(schedule) is True
    assert schedule.lease_expires_at is None


def test_enabled_automation_keeps_its_worker_lease():
    from types import SimpleNamespace
    from app.automation_worker import _release_paused_schedule_lease

    lease = datetime.now(timezone.utc)
    schedule = SimpleNamespace(enabled=True, lease_expires_at=lease)
    assert _release_paused_schedule_lease(schedule) is False
    assert schedule.lease_expires_at == lease
