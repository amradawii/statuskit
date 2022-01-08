import factory
from django.contrib.auth import get_user_model

from accounts.models import Membership, Organization

User = get_user_model()


class UserFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = User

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
