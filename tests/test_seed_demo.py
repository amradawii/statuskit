from io import StringIO

import pytest
from django.core.management import call_command
from django.urls import reverse

from accounts.models import Organization
from checks.models import CheckResult
from incidents.models import Incident, MaintenanceWindow
from metrics.models import DailyRollup
from monitors.models import Monitor
from statuspages.models import StatusPage, Subscriber


@pytest.mark.django_db
def test_seed_demo_creates_complete_workspace_and_is_idempotent(
    client, tmp_path, settings
):
    settings.MEDIA_ROOT = tmp_path

    out = StringIO()
    call_command("seed_demo", stdout=out)
    # Running a second time resets cleanly without duplicates.
    call_command("seed_demo", stdout=out)

    org = Organization.objects.get(slug="northwind")
    assert Monitor.objects.filter(organization=org).count() == 6
    assert CheckResult.objects.filter(monitor__organization=org).count() == 5 * 36
    assert DailyRollup.objects.filter(monitor__organization=org).count() == 5 * 90
    assert Incident.objects.filter(organization=org).count() == 2
    assert MaintenanceWindow.objects.filter(organization=org).count() == 1
    page = StatusPage.objects.get(slug="northwind")
    assert page.is_published is True
    assert page.logo_filename
    assert Subscriber.objects.filter(status_page=page).count() == 3

    # Demo account can sign in and view the dashboard and public status page.
    login_resp = client.post(
        reverse("accounts:login"),
        {"email": "demo@northwind.example", "password": "DemoPass2022!"},
    )
    assert login_resp.status_code == 302
    assert client.get(reverse("home")).status_code == 200
    assert (
        client.get(reverse("public_status_page", args=["northwind"])).status_code == 200
    )
