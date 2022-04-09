import io
import random
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone
from PIL import Image, ImageDraw

from accounts.models import Membership, Organization
from checks.models import CheckResult
from incidents.models import Incident, IncidentUpdate, MaintenanceWindow
from metrics.models import DailyRollup
from monitors.models import Monitor
from statuspages.models import StatusComponent, StatusPage, Subscriber

User = get_user_model()


def _build_demo_logo_bytes():
    img = Image.new("RGBA", (96, 96), (255, 255, 255, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle(
        [4, 4, 92, 92], radius=20, outline=(109, 40, 217, 255), width=6
    )
    draw.polygon(
        [
            (26, 68),
            (26, 28),
            (38, 28),
            (60, 56),
            (60, 28),
            (70, 28),
            (70, 68),
            (58, 68),
            (36, 40),
            (36, 68),
        ],
        fill=(109, 40, 217, 255),
    )
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class Command(BaseCommand):
    help = (
        "Seed a realistic demo organization with monitors, checks, incidents, "
        "rollups, maintenance, subscribers, and a branded public status page."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--email",
            default="demo@northwind.example",
            help="Demo owner account email address.",
        )
        parser.add_argument(
            "--password",
            default="DemoPass2022!",
            help="Demo owner account password.",
        )
        parser.add_argument(
            "--org",
            default="Northwind Store",
            help="Demo organization display name.",
        )
        parser.add_argument(
            "--slug",
            default="northwind",
            help="Demo organization and public status page slug.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        email = options["email"].strip().lower()
        password = options["password"]
        org_name = options["org"].strip()
        slug = options["slug"].strip().lower()

        now = timezone.now().replace(microsecond=0)
        today = now.date()
        # Keep placeholder .example monitors out of the live Beat queue while exploring.
        next_due = now + timedelta(days=365)

        Organization.objects.filter(slug=slug).delete()
        User.objects.filter(email=email).delete()

        user = User.objects.create_user(email=email, password=password)
        org = Organization.objects.create(
            name=org_name,
            slug=slug,
            alert_email=f"ops@{slug}.example",
        )
        Membership.objects.create(
            user=user, organization=org, role=Membership.ROLE_OWNER
        )

        m_store = Monitor.objects.create(
            organization=org,
            name="Storefront",
            monitor_type=Monitor.TYPE_HTTP,
            target=f"https://{slug}.example/",
            interval_seconds=Monitor.INTERVAL_1M,
            state=Monitor.STATE_UP,
            next_check_at=next_due,
            last_checked_at=now - timedelta(seconds=24),
            last_response_ms=142,
            ssl_expires_at=now + timedelta(days=68),
            ssl_issuer="Let's Encrypt (R3)",
            ssl_subject=f"{slug}.example",
        )
        m_checkout = Monitor.objects.create(
            organization=org,
            name="Checkout API",
            monitor_type=Monitor.TYPE_KEYWORD,
            target=f"https://api.{slug}.example/v1/health",
            keyword="ready",
            interval_seconds=Monitor.INTERVAL_1M,
            state=Monitor.STATE_UP,
            next_check_at=next_due,
            last_checked_at=now - timedelta(seconds=18),
            last_response_ms=96,
            ssl_expires_at=now + timedelta(days=11),
            ssl_issuer="Let's Encrypt (R3)",
            ssl_subject=f"api.{slug}.example",
        )
        m_ssl = Monitor.objects.create(
            organization=org,
            name="Customer Portal SSL",
            monitor_type=Monitor.TYPE_SSL,
            target=f"portal.{slug}.example:443",
            interval_seconds=Monitor.INTERVAL_5M,
            state=Monitor.STATE_UP,
            next_check_at=next_due,
            last_checked_at=now - timedelta(seconds=45),
            last_response_ms=64,
            ssl_expires_at=now + timedelta(days=74),
            ssl_issuer="DigiCert Inc (TLS RSA SHA256 2020 CA1)",
            ssl_subject=f"portal.{slug}.example",
        )
        m_search = Monitor.objects.create(
            organization=org,
            name="Search Service",
            monitor_type=Monitor.TYPE_HTTP,
            target=f"https://search.{slug}.example/health",
            interval_seconds=Monitor.INTERVAL_1M,
            state=Monitor.STATE_DOWN,
            consecutive_failures=3,
            next_check_at=next_due,
            last_checked_at=now - timedelta(seconds=31),
            last_response_ms=10002,
            last_cause="The server did not answer within 10 s.",
        )
        m_db = Monitor.objects.create(
            organization=org,
            name="Primary Database",
            monitor_type=Monitor.TYPE_TCP,
            target=f"db.{slug}.example:5432",
            interval_seconds=Monitor.INTERVAL_1M,
            state=Monitor.STATE_UP,
            next_check_at=next_due,
            last_checked_at=now - timedelta(seconds=12),
            last_response_ms=18,
        )
        m_staging = Monitor.objects.create(
            organization=org,
            name="Staging Preview",
            monitor_type=Monitor.TYPE_HTTP,
            target=f"https://staging.{slug}.example/",
            interval_seconds=Monitor.INTERVAL_5M,
            state=Monitor.STATE_PAUSED,
            next_check_at=None,
        )

        all_monitors = [m_store, m_checkout, m_ssl, m_search, m_db, m_staging]
        Monitor.objects.filter(pk__in=[m.id for m in all_monitors]).update(
            created_at=now - timedelta(days=95)
        )

        rng = random.Random(2022)
        base_latencies = {
            m_store.id: 138,
            m_checkout.id: 94,
            m_ssl.id: 62,
            m_search.id: 210,
            m_db.id: 19,
        }

        for mon in [m_store, m_checkout, m_ssl, m_search, m_db]:
            base = base_latencies[mon.id]
            for i in range(36):
                ts = now - timedelta(minutes=(36 - i) * 40)
                ms = max(
                    12,
                    int(base + rng.randint(-28, 42) + (35 if i in (14, 15, 29) else 0)),
                )
                is_fail = mon.id == m_search.id and i >= 33
                CheckResult.objects.create(
                    monitor=mon,
                    checked_at=ts,
                    ok=not is_fail,
                    status_code=(
                        None
                        if mon.monitor_type in (Monitor.TYPE_SSL, Monitor.TYPE_TCP)
                        else (None if is_fail else 200)
                    ),
                    response_ms=10002 if is_fail else ms,
                    dns_ms=rng.randint(4, 12),
                    connect_ms=rng.randint(8, 22),
                    tls_ms=(
                        rng.randint(18, 35)
                        if mon.monitor_type != Monitor.TYPE_TCP
                        else None
                    ),
                    ttfb_ms=(
                        ms - 20
                        if not is_fail
                        and mon.monitor_type
                        in (Monitor.TYPE_HTTP, Monitor.TYPE_KEYWORD)
                        else None
                    ),
                    cause="The server did not answer within 10 s." if is_fail else "",
                    region="default",
                )

        for mon in [m_store, m_checkout, m_ssl, m_search, m_db]:
            for offset in range(90):
                day = today - timedelta(days=89 - offset)
                up_s, down_s, maint_s, inc_cnt = 86400, 0, 0, 0
                if mon.id == m_store.id and offset == 64:
                    up_s, down_s, inc_cnt = 85200, 1200, 1
                elif mon.id == m_checkout.id and offset == 72:
                    up_s, down_s, inc_cnt = 84000, 2400, 1
                elif mon.id == m_checkout.id and offset == 40:
                    up_s, down_s, maint_s = 0, 0, 86400
                elif mon.id == m_search.id and offset == 89:
                    up_s, down_s, inc_cnt = 79200, 7200, 1
                elif mon.id == m_search.id and offset == 55:
                    up_s, down_s, inc_cnt = 83800, 2600, 1
                DailyRollup.objects.create(
                    monitor=mon,
                    date=day,
                    up_seconds=up_s,
                    down_seconds=down_s,
                    maintenance_seconds=maint_s,
                    incident_count=inc_cnt,
                    avg_ms=base_latencies[mon.id],
                    p95_ms=base_latencies[mon.id] + 48,
                )

        open_inc = Incident.objects.create(
            organization=org,
            monitor=m_search,
            title="Search Service is down",
            cause="The server did not answer within 10 s.",
            status=Incident.STATUS_IDENTIFIED,
            started_at=now - timedelta(minutes=34),
        )
        IncidentUpdate.objects.create(
            incident=open_inc,
            status=Incident.STATUS_INVESTIGATING,
            message=(
                "We are investigating timeouts affecting storefront product search."
            ),
            author=user,
            created_at=now - timedelta(minutes=32),
        )
        IncidentUpdate.objects.create(
            incident=open_inc,
            status=Incident.STATUS_IDENTIFIED,
            message=(
                "Identified a stuck index shard on search-node-2. "
                "Rebuilding the shard now."
            ),
            author=user,
            created_at=now - timedelta(minutes=14),
        )

        past_inc = Incident.objects.create(
            organization=org,
            monitor=m_checkout,
            title="Checkout API latency and errors",
            cause="The server returned HTTP 502 (expected 200).",
            status=Incident.STATUS_RESOLVED,
            started_at=now - timedelta(days=3, hours=2),
            resolved_at=now - timedelta(days=3, hours=1, minutes=42),
        )
        IncidentUpdate.objects.create(
            incident=past_inc,
            status=Incident.STATUS_INVESTIGATING,
            message="Investigating elevated 502 errors on Checkout API.",
            author=user,
            created_at=now - timedelta(days=3, hours=2),
        )
        IncidentUpdate.objects.create(
            incident=past_inc,
            status=Incident.STATUS_RESOLVED,
            message=(
                "Rolled back upstream proxy config; "
                "Checkout API is operating normally."
            ),
            author=user,
            created_at=now - timedelta(days=3, hours=1, minutes=42),
        )

        maint = MaintenanceWindow.objects.create(
            organization=org,
            title="Database storage expansion",
            description=(
                "Brief read-only window while expanding primary volume capacity."
            ),
            starts_at=now + timedelta(days=2, hours=2),
            ends_at=now + timedelta(days=2, hours=3),
        )
        maint.monitors.add(m_store, m_checkout)

        page = StatusPage.objects.create(
            organization=org,
            title=f"{org_name} Status",
            slug=slug,
            description=(
                f"Real-time uptime and incident updates for {org_name} services."
            ),
            accent_color="#6d28d9",
            is_published=True,
        )
        page.logo.save(f"{slug}.png", ContentFile(_build_demo_logo_bytes()), save=True)

        StatusComponent.objects.create(
            status_page=page,
            monitor=m_store,
            display_name="Storefront",
            group_name="Storefront",
            position=1,
        )
        StatusComponent.objects.create(
            status_page=page,
            monitor=m_checkout,
            display_name="Checkout API",
            group_name="Storefront",
            position=2,
        )
        StatusComponent.objects.create(
            status_page=page,
            monitor=m_search,
            display_name="Product Search",
            group_name="Core Services",
            position=1,
        )
        StatusComponent.objects.create(
            status_page=page,
            monitor=m_ssl,
            display_name="Customer Portal TLS",
            group_name="Security",
            position=1,
        )

        Subscriber.objects.create(
            status_page=page,
            email="alice@customer.example",
            is_confirmed=True,
            confirmed_at=now - timedelta(days=12),
        )
        Subscriber.objects.create(
            status_page=page,
            email="ops@partner.example",
            is_confirmed=True,
            confirmed_at=now - timedelta(days=4),
        )
        Subscriber.objects.create(
            status_page=page,
            email="bob@customer.example",
            is_confirmed=False,
        )

        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded demo organization '{org.name}' (monitor_id={m_store.id}).\n"
                f"  Email:       {email}\n"
                f"  Password:    {password}\n"
                f"  Status page: /s/{page.slug}/"
            )
        )
