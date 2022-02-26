from django import forms
from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.password_validation import validate_password
from django.db import transaction

from accounts.models import Membership, Organization

User = get_user_model()


class SignupForm(forms.Form):
    organization_name = forms.CharField(
        label="Team or company name",
        max_length=120,
        widget=forms.TextInput(
            attrs={
                "placeholder": "Acme Store",
                "autocomplete": "organization",
            }
        ),
    )
    email = forms.EmailField(
        label="Work email",
        widget=forms.EmailInput(
            attrs={
                "placeholder": "you@company.com",
                "autocomplete": "email",
            }
        ),
    )
    password1 = forms.CharField(
        label="Password",
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )
    password2 = forms.CharField(
        label="Confirm password",
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError(
                "An account with this email address already exists."
            )
        return email

    def clean_organization_name(self):
        name = self.cleaned_data["organization_name"].strip()
        if not name:
            raise forms.ValidationError("Please enter a team or company name.")
        return name

    def clean(self):
        cleaned = super().clean()
        password1 = cleaned.get("password1")
        password2 = cleaned.get("password2")
        if password1 and password2 and password1 != password2:
            self.add_error("password2", "The two password fields did not match.")
        elif password1:
            validate_password(password1)
        return cleaned

    @transaction.atomic
    def save(self):
        user = User.objects.create_user(
            email=self.cleaned_data["email"],
            password=self.cleaned_data["password1"],
        )
        org_name = self.cleaned_data["organization_name"]
        organization = Organization.objects.create(
            name=org_name,
            slug=Organization.generate_unique_slug(org_name),
        )
        Membership.objects.create(
            user=user,
            organization=organization,
            role=Membership.ROLE_OWNER,
        )
        return user, organization


class LoginForm(forms.Form):
    email = forms.EmailField(
        label="Email",
        widget=forms.EmailInput(
            attrs={
                "placeholder": "you@company.com",
                "autocomplete": "email",
            }
        ),
    )
    password = forms.CharField(
        label="Password",
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )

    def __init__(self, *args, request=None, **kwargs):
        self.request = request
        self.user_cache = None
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned = super().clean()
        email = (cleaned.get("email") or "").strip().lower()
        password = cleaned.get("password")
        if email and password:
            user = authenticate(self.request, username=email, password=password)
            if user is None:
                raise forms.ValidationError(
                    "We could not sign you in with that email and password."
                )
            if not user.is_active:
                raise forms.ValidationError("This account is inactive.")
            self.user_cache = user
        return cleaned

    def get_user(self):
        return self.user_cache


class OrganizationSettingsForm(forms.ModelForm):
    class Meta:
        model = Organization
        fields = ["name", "alert_email"]
        labels = {
            "name": "Organization name",
            "alert_email": "Team alert email (optional)",
        }
        help_texts = {
            "alert_email": (
                "Alerts always go to every active member. Add an optional shared "
                "inbox such as ops@company.com to copy it too."
            ),
        }
        widgets = {
            "name": forms.TextInput(attrs={"class": "sk-input"}),
            "alert_email": forms.EmailInput(
                attrs={"class": "sk-input", "placeholder": "ops@company.com"}
            ),
        }

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        if not name:
            raise forms.ValidationError("Please enter an organization name.")
        return name
