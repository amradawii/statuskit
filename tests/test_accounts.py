import pytest
from django.http import Http404
from django.urls import reverse

from accounts.models import Membership, Organization, User, get_org_object_or_404
from tests.factories import MembershipFactory, OrganizationFactory, UserFactory


@pytest.mark.django_db
def test_signup_creates_user_organization_and_owner_membership(client):
    response = client.post(
        reverse("accounts:signup"),
        {
            "organization_name": "Northwind Shop",
            "email": "Founder@Northwind.Example",
            "password1": "Str0ngPass!2022",
            "password2": "Str0ngPass!2022",
        },
    )
    assert response.status_code == 302
    assert response.url == reverse("home")

    user = User.objects.get(email="founder@northwind.example")
    org = Organization.objects.get(slug="northwind-shop")
    membership = Membership.objects.get(user=user, organization=org)
    assert membership.role == Membership.ROLE_OWNER

    home_response = client.get(reverse("home"))
    assert home_response.status_code == 200
    assert "Northwind Shop" in home_response.content.decode()


@pytest.mark.django_db
def test_signup_generates_unique_org_slugs_and_rejects_duplicate_email(client):
    OrganizationFactory(name="Northwind", slug="northwind")
    UserFactory(email="taken@example.com")

    dup_response = client.post(
        reverse("accounts:signup"),
        {
            "organization_name": "Northwind",
            "email": "TAKEN@example.com",
            "password1": "Str0ngPass!2022",
            "password2": "Str0ngPass!2022",
        },
    )
    assert dup_response.status_code == 200
    assert "already exists" in dup_response.content.decode()

    ok_response = client.post(
        reverse("accounts:signup"),
        {
            "organization_name": "Northwind",
            "email": "fresh@example.com",
            "password1": "Str0ngPass!2022",
            "password2": "Str0ngPass!2022",
        },
    )
    assert ok_response.status_code == 302
    assert Organization.objects.filter(slug="northwind-2").exists()


@pytest.mark.django_db
def test_login_and_logout_flow(client):
    membership = MembershipFactory(
        user=UserFactory(email="ops@example.com", password="CorrectHorse99!"),
        organization=OrganizationFactory(name="Ops Co"),
    )

    bad = client.post(
        reverse("accounts:login"),
        {"email": "ops@example.com", "password": "wrong-password"},
    )
    assert bad.status_code == 200
    assert (
        "We could not sign you in with that email and password." in bad.content.decode()
    )

    good = client.post(
        reverse("accounts:login"),
        {"email": "ops@example.com", "password": "CorrectHorse99!"},
    )
    assert good.status_code == 302
    assert client.get(reverse("home")).wsgi_request.organization == (
        membership.organization
    )

    get_logout = client.get(reverse("accounts:logout"))
    assert get_logout.status_code == 405

    post_logout = client.post(reverse("accounts:logout"))
    assert post_logout.status_code == 302
    assert post_logout.url == reverse("accounts:login")


@pytest.mark.django_db
def test_middleware_ignores_spoofed_foreign_org_in_session(client):
    own_membership = MembershipFactory()
    foreign_org = OrganizationFactory()

    client.force_login(own_membership.user)
    session = client.session
    session["current_org_id"] = foreign_org.id
    session.save()

    response = client.get(reverse("home"))
    assert response.status_code == 200
    assert response.wsgi_request.organization == own_membership.organization


@pytest.mark.django_db
def test_cross_org_isolation_helper_returns_404_for_other_org():
    m1 = MembershipFactory()
    m2 = MembershipFactory()

    found = get_org_object_or_404(Membership, m1.organization, pk=m1.pk)
    assert found == m1

    with pytest.raises(Http404):
        get_org_object_or_404(Membership, m1.organization, pk=m2.pk)

    with pytest.raises(Http404):
        get_org_object_or_404(Membership, None, pk=m1.pk)
