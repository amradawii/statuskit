from django import forms

from monitors.models import Monitor
from statuspages.models import StatusComponent, StatusPage


class StatusPageForm(forms.ModelForm):
    class Meta:
        model = StatusPage
        fields = ["title", "slug", "description", "is_published"]
        labels = {
            "title": "Page title",
            "slug": "Public URL slug",
            "description": "Introduction (optional)",
            "is_published": "Publish status page publicly",
        }
        help_texts = {
            "slug": "Customers will visit your status page at /s/<slug>/.",
        }
        widgets = {
            "title": forms.TextInput(attrs={"class": "sk-input"}),
            "slug": forms.TextInput(attrs={"class": "sk-input"}),
            "description": forms.Textarea(attrs={"class": "sk-textarea", "rows": 3}),
            "is_published": forms.CheckboxInput(
                attrs={
                    "class": "h-4 w-4 rounded border-stone-300 text-violet-700 "
                    "focus:ring-violet-700"
                }
            ),
        }


class StatusComponentForm(forms.ModelForm):
    class Meta:
        model = StatusComponent
        fields = ["monitor", "display_name", "group_name", "position"]
        labels = {
            "monitor": "Monitor to publish",
            "display_name": "Public display name (optional)",
            "group_name": "Group name (optional)",
            "position": "Sort order",
        }
        help_texts = {
            "display_name": "Leave blank to use the monitor's internal name.",
            "group_name": "For example: Storefront, API, or Infrastructure.",
        }
        widgets = {
            "monitor": forms.Select(attrs={"class": "sk-input"}),
            "display_name": forms.TextInput(
                attrs={"class": "sk-input", "placeholder": "Checkout"}
            ),
            "group_name": forms.TextInput(
                attrs={"class": "sk-input", "placeholder": "Storefront"}
            ),
            "position": forms.NumberInput(attrs={"class": "sk-input", "min": 0}),
        }

    def __init__(self, *args, status_page, **kwargs):
        super().__init__(*args, **kwargs)
        self.status_page = status_page
        existing_ids = status_page.components.values_list("monitor_id", flat=True)
        self.fields["monitor"].queryset = Monitor.objects.for_org(
            status_page.organization
        ).exclude(id__in=existing_ids)


class SubscribeForm(forms.Form):
    email = forms.EmailField(
        label="Email address",
        widget=forms.EmailInput(
            attrs={
                "class": "sk-input",
                "placeholder": "you@company.com",
                "autocomplete": "email",
            }
        ),
    )
