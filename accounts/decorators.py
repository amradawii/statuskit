from functools import wraps

from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden


def org_login_required(view_func):
    """Require an authenticated user with an active organization."""

    @login_required
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if getattr(request, "organization", None) is None:
            return HttpResponseForbidden(
                "Your account does not belong to an organization."
            )
        return view_func(request, *args, **kwargs)

    return _wrapped
