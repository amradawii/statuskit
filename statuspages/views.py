import re
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.core import signing
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_POST

from accounts.decorators import org_login_required
from statuskit.ratelimit import rate_limit
from statuspages.branding import contrast_ratio_on_white
from statuspages.forms import StatusComponentForm, StatusPageForm, SubscribeForm
from statuspages.models import StatusComponent, StatusPage, Subscriber
from statuspages.services import (
    build_public_status_context,
    get_or_create_org_status_page,
)
from statuspages.subscribers import (
    confirm_subscriber,
    subscribe_email,
    unsubscribe_subscriber,
    verify_confirm_token,
    verify_unsubscribe_token,
)

SAFE_LOGO_FILENAME_RE = re.compile(r"^[0-9a-f]{32}\.(png|jpg|jpeg|webp)$")
LOGO_CONTENT_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}


@require_GET
def serve_statuspage_logo(request, filename):
    """Locked-down media view serving validated raster logos only."""
    if not SAFE_LOGO_FILENAME_RE.match(filename):
        raise Http404("Logo not found.")

    logos_dir = (Path(settings.MEDIA_ROOT) / "statuspage_logos").resolve()
    target_path = (logos_dir / filename).resolve()
    if target_path.parent != logos_dir or not target_path.is_file():
        raise Http404("Logo not found.")

    content_type = LOGO_CONTENT_TYPES.get(target_path.suffix.lower())
    if not content_type:
        raise Http404("Logo not found.")

    response = HttpResponse(target_path.read_bytes(), content_type=content_type)
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Security-Policy"] = "default-src 'none'"
    response["Cache-Control"] = "public, max-age=86400"
    return response


def public_status_page(request, slug):
    status_page = get_object_or_404(
        StatusPage.objects.select_related("organization"),
        slug=slug,
        is_published=True,
    )
    context = build_public_status_context(status_page)
    context["subscribe_form"] = SubscribeForm()
    return render(request, "statuspages/public.html", context)


@require_POST
@rate_limit("subscribe", limit=5, window_seconds=60)
def public_status_subscribe(request, slug):
    status_page = get_object_or_404(
        StatusPage.objects.select_related("organization"),
        slug=slug,
        is_published=True,
    )
    form = SubscribeForm(request.POST)
    if form.is_valid():
        subscribe_email(status_page, form.cleaned_data["email"], request=request)
        messages.success(
            request,
            "Check your inbox and click the confirmation link to receive updates.",
        )
        return redirect("public_status_page", slug=status_page.slug)

    context = build_public_status_context(status_page)
    context["subscribe_form"] = form
    return render(request, "statuspages/public.html", context, status=400)


def public_status_confirm(request, slug, token):
    status_page = get_object_or_404(
        StatusPage.objects.select_related("organization"),
        slug=slug,
        is_published=True,
    )
    try:
        subscriber = verify_confirm_token(token, status_page)
    except signing.SignatureExpired:
        return render(
            request,
            "statuspages/subscription_result.html",
            {
                "status_page": status_page,
                "ok": False,
                "heading": "Confirmation link expired",
                "detail": (
                    "This confirmation link has expired. Please subscribe again on "
                    "the status page to request a fresh link."
                ),
            },
            status=400,
        )
    except signing.BadSignature:
        return render(
            request,
            "statuspages/subscription_result.html",
            {
                "status_page": status_page,
                "ok": False,
                "heading": "Invalid confirmation link",
                "detail": (
                    "This confirmation link is not valid. Please check the link in "
                    "your email or subscribe again."
                ),
            },
            status=400,
        )

    confirm_subscriber(subscriber)
    return render(
        request,
        "statuspages/subscription_result.html",
        {
            "status_page": status_page,
            "ok": True,
            "heading": "Subscription confirmed",
            "detail": (
                f"{subscriber.email} will now receive incident updates for "
                f"{status_page.title}."
            ),
        },
    )


def public_status_unsubscribe(request, slug, token):
    status_page = get_object_or_404(
        StatusPage.objects.select_related("organization"),
        slug=slug,
    )
    try:
        subscriber = verify_unsubscribe_token(token, status_page)
    except signing.BadSignature:
        return render(
            request,
            "statuspages/subscription_result.html",
            {
                "status_page": status_page,
                "ok": False,
                "heading": "Invalid unsubscribe link",
                "detail": (
                    "This unsubscribe link is not valid. Please use the link from "
                    "a recent status email."
                ),
            },
            status=400,
        )

    unsubscribe_subscriber(subscriber)
    return render(
        request,
        "statuspages/subscription_result.html",
        {
            "status_page": status_page,
            "ok": True,
            "heading": "You have been unsubscribed",
            "detail": (
                f"{subscriber.email} will no longer receive updates from "
                f"{status_page.title}."
            ),
        },
    )


@org_login_required
def status_page_manage(request):
    status_page = get_or_create_org_status_page(request.organization)
    if request.method == "POST":
        form = StatusPageForm(request.POST, request.FILES, instance=status_page)
        if form.is_valid():
            form.save()
            if form.color_adjustment_note:
                messages.info(request, form.color_adjustment_note)
            messages.success(request, "Status page settings were saved.")
            return redirect("statuspages:manage")
    else:
        form = StatusPageForm(instance=status_page)

    component_form = StatusComponentForm(status_page=status_page)
    components = list(
        status_page.components.select_related("monitor").order_by(
            "group_name", "position", "id"
        )
    )
    contrast_ratio = contrast_ratio_on_white(status_page.accent_color)

    return render(
        request,
        "statuspages/manage.html",
        {
            "status_page": status_page,
            "form": form,
            "component_form": component_form,
            "components": components,
            "contrast_ratio": contrast_ratio,
            "nav_section": "status_page",
        },
    )


@org_login_required
@require_POST
def status_component_add(request):
    status_page = get_or_create_org_status_page(request.organization)
    form = StatusComponentForm(request.POST, status_page=status_page)
    if form.is_valid():
        component = form.save(commit=False)
        component.status_page = status_page
        component.full_clean()
        component.save()
        messages.success(request, f'"{component.label}" was added to your status page.')
    else:
        messages.error(request, "Could not add that monitor to your status page.")
    return redirect("statuspages:manage")


@org_login_required
@require_POST
def status_component_remove(request, pk):
    status_page = get_or_create_org_status_page(request.organization)
    component = StatusComponent.objects.filter(pk=pk, status_page=status_page).first()
    if component is None:
        raise Http404("The requested component was not found.")
    label = component.label
    component.delete()
    messages.success(request, f'"{label}" was removed from your status page.')
    return redirect("statuspages:manage")


@org_login_required
def subscriber_list(request):
    status_page = get_or_create_org_status_page(request.organization)
    subscribers = list(status_page.subscribers.all())
    confirmed_count = sum(1 for s in subscribers if s.is_active)
    pending_count = sum(
        1 for s in subscribers if not s.is_confirmed and s.unsubscribed_at is None
    )
    return render(
        request,
        "statuspages/subscribers.html",
        {
            "status_page": status_page,
            "subscribers": subscribers,
            "confirmed_count": confirmed_count,
            "pending_count": pending_count,
            "nav_section": "subscribers",
        },
    )


@org_login_required
@require_POST
def subscriber_remove(request, pk):
    status_page = get_or_create_org_status_page(request.organization)
    subscriber = Subscriber.objects.filter(pk=pk, status_page=status_page).first()
    if subscriber is None:
        raise Http404("The requested subscriber was not found.")
    email = subscriber.email
    subscriber.delete()
    messages.success(request, f"{email} was removed from subscribers.")
    return redirect("statuspages:subscribers")
