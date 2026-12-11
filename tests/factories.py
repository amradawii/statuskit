import factory
from django.contrib.auth import get_user_model

from accounts.models import Membership, Organization
from monitors.models import Monitor

User = get_user_model()


class UserFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = User
        skip_postgeneration_save = True

    email = factory.Sequence(lambda n: f"user{n}@example.com")

    @factory.post_generation
    def password(obj, create, extracted, **kwargs):
        raw_password = extracted or "StrongPass123!"
        obj.set_password(raw_password)
        if create:
            obj.save(update_fields=["password"])


class OrganizationFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Organization

    name = factory.Sequence(lambda n: f"Acme Team {n}")
    slug = factory.LazyAttribute(
        lambda obj: Organization.generate_unique_slug(obj.name)
    )


class MembershipFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Membership

    user = factory.SubFactory(UserFactory)
    organization = factory.SubFactory(OrganizationFactory)
    role = Membership.ROLE_OWNER


class MonitorFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Monitor

    organization = factory.SubFactory(OrganizationFactory)
    name = factory.Sequence(lambda n: f"Storefront {n}")
    monitor_type = Monitor.TYPE_HTTP
    target = factory.Sequence(lambda n: f"https://service{n}.example.com/health")
    interval_seconds = Monitor.INTERVAL_1M
    timeout_seconds = 10
    expected_status_code = 200
