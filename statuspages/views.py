from django.contrib import messages
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.decorators import org_login_required
from statuspages.forms import StatusComponentForm, StatusPageForm
from statuspages.models import StatusComponent, StatusPage
from statuspages.services import (
    build_public_status_context,
    get_or_create_org_status_page,
)


def public_status_page(request, slug):
    status_page = get_object_or_404(
        StatusPage.objects.select_related("organization"),
        slug=slug,
        is_published=True,
    )
    context = build_public_status_context(status_page)
    return render(request, "statuspages/public.html", context)


@org_login_required
def status_page_manage(request):
    status_page = get_or_create_org_status_page(request.organization)
    if request.method == "POST":
        form = StatusPageForm(request.POST, instance=status_page)
        if form.is_valid():
            form.save()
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

    return render(
        request,
        "statuspages/manage.html",
        {
            "status_page": status_page,
            "form": form,
            "component_form": component_form,
            "components": components,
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
