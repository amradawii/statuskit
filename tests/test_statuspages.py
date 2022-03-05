from datetime import date, datetime, timedelta
from datetime import timezone as dt_timezone

import pytest
from django.urls import reverse
from freezegun import freeze_time

from incidents.models import Incident
from metrics.models import DailyRollup
from monitors.models import Monitor
from statuspages.models import StatusComponent, StatusPage
from statuspages.services import (
    BAR_COLORS,
    build_90_day_bars_from_rollups,
    compute_overall_banner,
)
from tests.factories import MembershipFactory, MonitorFactory, OrganizationFactory


@pytest.mark.django_db
def test_overall_banner_logic():
    org = OrganizationFactory()
    m1 = MonitorFactory(organization=org, state=Monitor.STATE_UP)
    m2 = MonitorFactory(organization=org, state=Monitor.STATE_UP)

    assert compute_overall_banner([m1, m2])["label"] == "All systems operational"
    assert compute_overall_banner([m1, m2])["color"] == "green"

    m2.state = Monitor.STATE_MAINTENANCE
    assert compute_overall_banner([m1, m2])["color"] == "blue"

    m2.state = Monitor.STATE_DOWN
    partial = compute_overall_banner([m1, m2])
    assert partial["label"] == "Partial outage"
    assert partial["color"] == "yellow"

    m1.state = Monitor.STATE_DOWN
    major = compute_overall_banner([m1, m2])
    assert major["label"] == "Major outage"
    assert major["color"] == "red"


@pytest.mark.django_db
def test_90_day_bars_colors_and_tooltips_from_rollups():
    monitor = MonitorFactory()
    today = date(2022, 3, 5)

    r_ok = DailyRollup.objects.create(
        monitor=monitor,
        date=today,
        up_seconds=86400,
        down_seconds=0,
        incident_count=0,
    )
    r_degraded = DailyRollup.objects.create(
        monitor=monitor,
        date=today - timedelta(days=1),
        up_seconds=84600,
        down_seconds=1800,  # 97.917% -> yellow degraded
        incident_count=1,
    )
    r_down = DailyRollup.objects.create(
        monitor=monitor,
        date=today - timedelta(days=2),
        up_seconds=70000,
        down_seconds=16400,  # 81.019% -> red down
        incident_count=2,
    )
    r_maint = DailyRollup.objects.create(
        monitor=monitor,
        date=today - timedelta(days=3),
        up_seconds=0,
        down_seconds=0,
        maintenance_seconds=86400,
    )

    rollups_map = {r.date: r for r in [r_ok, r_degraded, r_down, r_maint]}
    bars, overall_pct = build_90_day_bars_from_rollups(rollups_map, today)
    assert len(bars) == 90

    by_date = {b["date"]: b for b in bars}
    assert by_date[today]["color"] == BAR_COLORS["operational"]
    assert "100% uptime" in by_date[today]["tooltip"]

    assert by_date[today - timedelta(days=1)]["color"] == BAR_COLORS["degraded"]
    assert "1 incident" in by_date[today - timedelta(days=1)]["tooltip"]

    assert by_date[today - timedelta(days=2)]["color"] == BAR_COLORS["down"]
    assert "2 incidents" in by_date[today - timedelta(days=2)]["tooltip"]

    assert by_date[today - timedelta(days=3)]["color"] == BAR_COLORS["maintenance"]
    assert "Scheduled maintenance" in by_date[today - timedelta(days=3)]["tooltip"]

    assert by_date[today - timedelta(days=10)]["color"] == BAR_COLORS["no_data"]
    assert "No data" in by_date[today - timedelta(days=10)]["tooltip"]
    assert overall_pct is not None and 90.0 < overall_pct < 95.0


@pytest.mark.django_db
@freeze_time("2022-03-05 18:00:00")
def test_public_status_page_hides_private_monitors_and_private_incidents(client):
    org = OrganizationFactory(name="Northwind", slug="northwind")
    page = StatusPage.objects.create(
        organization=org,
        title="Northwind Status",
        slug="northwind",
        is_published=True,
    )
    public_mon = MonitorFactory(
        organization=org, name="Public Storefront", state=Monitor.STATE_UP
    )
    private_mon = MonitorFactory(
        organization=org, name="Internal Admin DB", state=Monitor.STATE_DOWN
    )
    StatusComponent.objects.create(
        status_page=page,
        monitor=public_mon,
        display_name="Storefront",
        group_name="Core",
    )
    DailyRollup.objects.create(
        monitor=public_mon,
        date=date(2022, 3, 5),
        up_seconds=86400,
        down_seconds=0,
    )
    Incident.objects.create(
        organization=org,
        monitor=private_mon,
        title="Internal Admin DB is down",
        cause="Connection refused",
        started_at=datetime(2022, 3, 5, 17, 0, 0, tzinfo=dt_timezone.utc),
    )

    resp = client.get(reverse("public_status_page", args=["northwind"]))
    assert resp.status_code == 200
    body = resp.content.decode()

    assert "Northwind Status" in body
    assert "All systems operational" in body
    assert "Storefront" in body
    assert "Core" in body
    assert "Internal Admin DB" not in body
    assert "Connection refused" not in body

    # Unpublished status page returns 404.
    page.is_published = False
    page.save()
    assert (
        client.get(reverse("public_status_page", args=["northwind"])).status_code == 404
    )


@pytest.mark.django_db
def test_status_page_management_enforces_org_isolation(client):
    m1 = MembershipFactory()
    m2 = MembershipFactory()
    own_mon = MonitorFactory(organization=m1.organization, name="Own Web")
    foreign_mon = MonitorFactory(organization=m2.organization, name="Foreign Web")

    client.force_login(m1.user)
    resp = client.get(reverse("statuspages:manage"))
    assert resp.status_code == 200

    # Adding own monitor works.
    add_ok = client.post(
        reverse("statuspages:component_add"),
        {
            "monitor": own_mon.pk,
            "display_name": "Web App",
            "group_name": "Public",
            "position": 1,
        },
    )
    assert add_ok.status_code == 302
    assert StatusComponent.objects.filter(monitor=own_mon).exists()

    # Attempting to add another org's monitor fails cleanly.
    client.post(
        reverse("statuspages:component_add"),
        {
            "monitor": foreign_mon.pk,
            "display_name": "Stolen",
            "group_name": "",
            "position": 0,
        },
    )
    assert not StatusComponent.objects.filter(monitor=foreign_mon).exists()

    # Removing another org's component returns 404.
    foreign_page = StatusPage.objects.create(
        organization=m2.organization, title="Other", slug="other-org"
    )
    foreign_comp = StatusComponent.objects.create(
        status_page=foreign_page, monitor=foreign_mon
    )
    assert (
        client.post(
            reverse("statuspages:component_remove", args=[foreign_comp.pk])
        ).status_code
        == 404
    )
