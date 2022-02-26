from django import forms

from monitors.models import Monitor


class MonitorForm(forms.ModelForm):
    class Meta:
        model = Monitor
        fields = [
            "name",
            "monitor_type",
            "target",
            "interval_seconds",
            "timeout_seconds",
            "expected_status_code",
            "keyword",
            "keyword_should_exist",
            "follow_redirects",
        ]
        labels = {
            "name": "Monitor name",
            "monitor_type": "Check type",
            "target": "Target URL or host",
            "interval_seconds": "Check interval",
            "timeout_seconds": "Timeout (seconds)",
            "expected_status_code": "Expected HTTP status",
            "keyword": "Keyword text",
            "keyword_should_exist": "Page must contain this keyword",
            "follow_redirects": "Follow HTTP redirects",
        }
        help_texts = {
            "target": (
                "Full URL for HTTP/Keyword (https://example.com), domain for SSL "
                "(example.com), or host:port for TCP (db.example.com:5432)."
            ),
            "keyword": "Required for Keyword monitors.",
            "keyword_should_exist": (
                "Uncheck to alert when the keyword appears on the page."
            ),
        }
        widgets = {
            "name": forms.TextInput(
                attrs={"class": "sk-input", "placeholder": "Storefront homepage"}
            ),
            "monitor_type": forms.Select(attrs={"class": "sk-input"}),
            "target": forms.TextInput(
                attrs={
                    "class": "sk-input",
                    "placeholder": "https://store.example.com/health",
                }
            ),
            "interval_seconds": forms.Select(attrs={"class": "sk-input"}),
            "timeout_seconds": forms.NumberInput(
                attrs={"class": "sk-input", "min": 1, "max": 30}
            ),
            "expected_status_code": forms.NumberInput(
                attrs={"class": "sk-input", "min": 100, "max": 599}
            ),
            "keyword": forms.TextInput(
                attrs={"class": "sk-input", "placeholder": "Add to cart"}
            ),
            "keyword_should_exist": forms.CheckboxInput(
                attrs={
                    "class": "h-4 w-4 rounded border-stone-300 text-violet-700 "
                    "focus:ring-violet-700"
                }
            ),
            "follow_redirects": forms.CheckboxInput(
                attrs={
                    "class": "h-4 w-4 rounded border-stone-300 text-violet-700 "
                    "focus:ring-violet-700"
                }
            ),
        }
