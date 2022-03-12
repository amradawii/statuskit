from django import forms

from incidents.models import Incident, IncidentUpdate, MaintenanceWindow
from monitors.models import Monitor


class IncidentUpdateForm(forms.ModelForm):
    class Meta:
        model = IncidentUpdate
        fields = ["status", "message"]
        labels = {
            "status": "Status",
            "message": "Update message",
        }
        widgets = {
            "status": forms.Select(attrs={"class": "sk-input"}),
            "message": forms.Textarea(
                attrs={
                    "class": "sk-textarea",
                    "rows": 3,
                    "placeholder": (
                        "Share what you found, what you are doing, or confirm recovery."
                    ),
                }
            ),
        }

    def __init__(self, *args, incident=None, **kwargs):
        super().__init__(*args, **kwargs)
        if incident is not None and not self.is_bound:
            next_status = {
                Incident.STATUS_INVESTIGATING: Incident.STATUS_IDENTIFIED,
                Incident.STATUS_IDENTIFIED: Incident.STATUS_MONITORING,
                Incident.STATUS_MONITORING: Incident.STATUS_RESOLVED,
                Incident.STATUS_RESOLVED: Incident.STATUS_RESOLVED,
            }.get(incident.status, Incident.STATUS_INVESTIGATING)
            self.fields["status"].initial = next_status


class MaintenanceWindowForm(forms.ModelForm):
    starts_at = forms.DateTimeField(
        label="Starts at (UTC)",
        input_formats=["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"],
        widget=forms.DateTimeInput(
            format="%Y-%m-%dT%H:%M",
            attrs={"type": "datetime-local", "class": "sk-input"},
        ),
    )
    ends_at = forms.DateTimeField(
        label="Ends at (UTC)",
        input_formats=["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"],
        widget=forms.DateTimeInput(
            format="%Y-%m-%dT%H:%M",
            attrs={"type": "datetime-local", "class": "sk-input"},
        ),
    )

    class Meta:
        model = MaintenanceWindow
        fields = ["title", "description", "monitors", "starts_at", "ends_at"]
        labels = {
            "title": "Maintenance title",
            "description": "Details for customers (optional)",
            "monitors": "Affected monitors (leave unchecked for all monitors)",
        }
        widgets = {
            "title": forms.TextInput(
                attrs={
                    "class": "sk-input",
                    "placeholder": "Database upgrade",
                }
            ),
            "description": forms.Textarea(
                attrs={
                    "class": "sk-textarea",
                    "rows": 3,
                    "placeholder": (
                        "Brief downtime expected while upgrading PostgreSQL."
                    ),
                }
            ),
            "monitors": forms.CheckboxSelectMultiple(),
        }

    def __init__(self, *args, organization, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["monitors"].queryset = Monitor.objects.for_org(organization)
        self.fields["monitors"].required = False
