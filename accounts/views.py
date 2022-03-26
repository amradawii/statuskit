from django.contrib import messages
from django.contrib.auth import login, logout
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from accounts.decorators import org_login_required
from accounts.forms import LoginForm, OrganizationSettingsForm, SignupForm
from statuskit.ratelimit import rate_limit


@rate_limit("signup", limit=5, window_seconds=60)
def signup_view(request):
    if request.user.is_authenticated:
        return redirect("home")

    if request.method == "POST":
        form = SignupForm(request.POST)
        if form.is_valid():
            user, organization = form.save()
            login(request, user)
            request.session["current_org_id"] = organization.id
            return redirect("home")
    else:
        form = SignupForm()

    return render(request, "accounts/signup.html", {"form": form})


@rate_limit("login", limit=10, window_seconds=60)
def login_view(request):
    if request.user.is_authenticated:
        return redirect("home")

    next_url = request.POST.get("next") or request.GET.get("next") or ""
    if request.method == "POST":
        form = LoginForm(request.POST, request=request)
        if form.is_valid():
            login(request, form.get_user())
            if next_url and url_has_allowed_host_and_scheme(
                next_url, allowed_hosts={request.get_host()}
            ):
                return redirect(next_url)
            return redirect("home")
    else:
        form = LoginForm(request=request)

    return render(
        request,
        "accounts/login.html",
        {"form": form, "next": next_url},
    )


@require_POST
def logout_view(request):
    logout(request)
    return redirect("accounts:login")


def _build_landing_preview_bars(count=60, degraded_at=(), maint_at=()):
    bars = []
    for idx in range(count):
        if idx in maint_at:
            color = "#2563eb"
            tip = f"Day {idx + 1}: Scheduled maintenance"
        elif idx in degraded_at:
            color = "#ca8a04"
            tip = f"Day {idx + 1}: 99.12% uptime · 1 incident"
        else:
            color = "#16a34a"
            tip = f"Day {idx + 1}: 100% uptime · 0 incidents"
        bars.append(
            {
                "x": idx * 10,
                "color": color,
                "delay": f"{idx * 10}ms",
                "tooltip": tip,
            }
        )
    return bars


def home_view(request):
    if (
        request.user.is_authenticated
        and getattr(request, "organization", None) is not None
    ):
        from monitors.views import monitor_list

        return monitor_list(request)

    return render(
        request,
        "landing.html",
        {
            "preview_storefront_bars": _build_landing_preview_bars(
                count=60, degraded_at=(41,)
            ),
            "preview_api_bars": _build_landing_preview_bars(
                count=60, degraded_at=(48,), maint_at=(25,)
            ),
            "preview_ssl_bars": _build_landing_preview_bars(count=60),
        },
    )


@org_login_required
def settings_view(request):
    organization = request.organization
    if request.method == "POST":
        form = OrganizationSettingsForm(request.POST, instance=organization)
        if form.is_valid():
            form.save()
            messages.success(request, "Organization settings were saved.")
            return redirect("accounts:settings")
    else:
        form = OrganizationSettingsForm(instance=organization)

    return render(
        request,
        "accounts/settings.html",
        {
            "form": form,
            "nav_section": "settings",
        },
    )
