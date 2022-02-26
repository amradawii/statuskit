import pytest
from django.urls import reverse

from tests.factories import MembershipFactory


@pytest.mark.django_db
def test_anonymous_home_renders_landing_page_without_login_redirect(client):
    response = client.get(reverse("home"))
    assert response.status_code == 200
    body = response.content.decode()
    assert "Know when something breaks." in body
    assert reverse("accounts:signup") in body
    assert reverse("accounts:login") in body
    assert "sk-bar-grow" in body


@pytest.mark.django_db
def test_authenticated_home_renders_organization_dashboard(client):
    membership = MembershipFactory()
    client.force_login(membership.user)

    response = client.get(reverse("home"))
    assert response.status_code == 200
    body = response.content.decode()
    assert membership.organization.name in body
    assert "All monitors" in body
