from accounts.models import Membership


class CurrentOrganizationMiddleware:
    """Attach request.organization and request.membership for signed-in users."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.organization = None
        request.membership = None

        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            memberships = Membership.objects.select_related("organization").filter(
                user=user
            )
            membership = None
            selected_org_id = request.session.get("current_org_id")
            if selected_org_id is not None:
                membership = memberships.filter(organization_id=selected_org_id).first()
            if membership is None:
                membership = memberships.first()
                if membership is not None:
                    request.session["current_org_id"] = membership.organization_id
            if membership is not None:
                request.membership = membership
                request.organization = membership.organization

        return self.get_response(request)
