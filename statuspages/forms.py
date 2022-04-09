from django import forms

from monitors.models import Monitor
from statuspages.branding import ensure_accessible_accent_color, validate_logo_upload
from statuspages.models import StatusComponent, StatusPage


class StatusPageForm(forms.ModelForm):
    logo = forms.FileField(
        required=False,
        label="Team logo (PNG, JPEG, or WebP, max 1 MB)",
        widget=forms.FileInput(
            attrs={
                "accept": "image/png,image/jpeg,image/webp",
                "class": (
                    "block w-full text-[14px] text-stone-700 file:mr-4 "
                    "file:h-11 file:rounded-lg file:border file:border-stone-200 "
                    "file:bg-white file:px-4 file:text-[14px] file:font-medium "
                    "file:text-stone-800 hover:file:bg-stone-50"
                ),
            }
        ),
    )
    accent_color = forms.CharField(
        max_length=20,
        required=False,
        label="Accent colour (hex)",
        help_text=(
            "Checked automatically for WCAG AA readability (4.5:1 on white). "
            "Very light colours are darkened automatically."
        ),
        widget=forms.TextInput(
            attrs={
                "class": "sk-input",
                "placeholder": "#6d28d9",
            }
        ),
    )
    remove_logo = forms.BooleanField(
        required=False,
        label="Remove current logo",
        widget=forms.CheckboxInput(
            attrs={
                "class": "h-4 w-4 rounded border-stone-300 text-violet-700 "
                "focus:ring-violet-700"
            }
        ),
    )

    class Meta:
        model = StatusPage
        fields = [
            "title",
            "slug",
            "description",
            "logo",
            "accent_color",
            "is_published",
        ]
        labels = {
            "title": "Page title",
            "slug": "Public URL slug",
            "description": "Introduction (optional)",
            "logo": "Team logo (PNG, JPEG, or WebP, max 1 MB)",
            "accent_color": "Accent colour (hex)",
            "is_published": "Publish status page publicly",
        }
        help_texts = {
            "slug": "Customers will visit your status page at /s/<slug>/.",
            "accent_color": (
                "Checked automatically for WCAG AA readability (4.5:1 on white). "
                "Very light colours are darkened automatically."
            ),
        }
        widgets = {
            "title": forms.TextInput(attrs={"class": "sk-input"}),
            "slug": forms.TextInput(attrs={"class": "sk-input"}),
            "description": forms.Textarea(attrs={"class": "sk-textarea", "rows": 3}),
            "logo": forms.FileInput(
                attrs={
                    "accept": "image/png,image/jpeg,image/webp",
                    "class": (
                        "block w-full text-[14px] text-stone-700 file:mr-4 "
                        "file:h-11 file:rounded-lg file:border file:border-stone-200 "
                        "file:bg-white file:px-4 file:text-[14px] file:font-medium "
                        "file:text-stone-800 hover:file:bg-stone-50"
                    ),
                }
            ),
            "accent_color": forms.TextInput(
                attrs={
                    "class": "sk-input",
                    "placeholder": "#6d28d9",
                    "maxlength": 7,
                }
            ),
            "is_published": forms.CheckboxInput(
                attrs={
                    "class": "h-4 w-4 rounded border-stone-300 text-violet-700 "
                    "focus:ring-violet-700"
                }
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.color_adjustment_note = ""
        self.contrast_ratio = None
        if not (self.instance and self.instance.logo):
            self.fields.pop("remove_logo", None)

    def clean_logo(self):
        uploaded = self.cleaned_data.get("logo")
        if uploaded and hasattr(uploaded, "read"):
            validate_logo_upload(uploaded)
        return uploaded

    def clean_accent_color(self):
        raw = self.cleaned_data.get("accent_color", "")
        adjusted, was_adjusted, ratio = ensure_accessible_accent_color(raw)
        self.contrast_ratio = ratio
        if was_adjusted:
            self.color_adjustment_note = (
                f"Your accent colour had low contrast on white, so it was darkened "
                f"from {raw.strip()} to {adjusted} for readability ({ratio}:1)."
            )
        return adjusted

    def save(self, commit=True):
        instance = super().save(commit=False)
        if self.cleaned_data.get("remove_logo") and not self.files.get("logo"):
            if instance.logo:
                instance.logo.delete(save=False)
            instance.logo = ""
        if commit:
            instance.save()
        return instance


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
