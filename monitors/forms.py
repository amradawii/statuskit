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
