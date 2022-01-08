import pytest

from statuskit.tasks import ping


@pytest.mark.django_db
def test_health_view_returns_ok(client):
    response = client.get("/health/")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_celery_eager_ping_task():
    result = ping.delay()
    assert result.get() == "pong"
