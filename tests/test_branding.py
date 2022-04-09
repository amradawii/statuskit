import io

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from PIL import Image

from statuspages.branding import contrast_ratio_on_white, ensure_accessible_accent_color
from statuspages.models import StatusPage
from tests.factories import MembershipFactory


def _make_image_bytes(fmt="PNG", size=(128, 128), color=(109, 40, 217)):
    buf = io.BytesIO()
    img = Image.new("RGB", size, color)
    img.save(buf, format=fmt)
    return buf.getvalue()


def test_accent_color_contrast_auto_darkens_light_colors_and_keeps_accessible_ones():
    kept, adjusted, ratio = ensure_accessible_accent_color("#6d28d9")
    assert kept == "#6d28d9"
    assert adjusted is False
    assert ratio >= 4.5

    darkened, was_adjusted, new_ratio = ensure_accessible_accent_color("#facc15")
    assert was_adjusted is True
    assert darkened != "#facc15"
    assert new_ratio >= 4.5
    assert contrast_ratio_on_white(darkened) >= 4.5

    white_fixed, white_adj, white_ratio = ensure_accessible_accent_color("#ffffff")
    assert white_adj is True
    assert white_ratio >= 4.5


@pytest.mark.django_db
def test_logo_upload_accepts_png_jpeg_webp_and_serves_locked_down(client, tmp_path):
    with override_settings(MEDIA_ROOT=tmp_path):
        membership = MembershipFactory()
        client.force_login(membership.user)

        for fmt, ext, mime in [
            ("PNG", "png", "image/png"),
            ("JPEG", "jpg", "image/jpeg"),
            ("WEBP", "webp", "image/webp"),
        ]:
            upload = SimpleUploadedFile(
                f"brand.{ext}",
                _make_image_bytes(fmt=fmt),
                content_type=mime,
            )
            resp = client.post(
                reverse("statuspages:manage"),
                {
                    "title": "Branded Co",
                    "slug": "branded-co",
                    "description": "Custom branded page",
                    "accent_color": "#0f766e",
                    "is_published": "on",
                    "logo": upload,
                },
            )
            assert resp.status_code == 302

            page = StatusPage.objects.get(organization=membership.organization)
            assert page.accent_color == "#0f766e"
            assert page.logo_filename.endswith(f".{ext}")

            media_resp = client.get(
                reverse("statuspage_logo", args=[page.logo_filename])
            )
            assert media_resp.status_code == 200
            assert media_resp["Content-Type"] == mime
            assert media_resp["X-Content-Type-Options"] == "nosniff"
            assert media_resp["Content-Security-Policy"] == "default-src 'none'"

        pub_resp = client.get(reverse("public_status_page", args=["branded-co"]))
        assert pub_resp.status_code == 200
        pub_body = pub_resp.content.decode()
        assert "#0f766e" in pub_body
        assert page.logo_filename in pub_body


@pytest.mark.django_db
def test_invalid_logo_uploads_and_path_traversal_are_rejected(client, tmp_path):
    with override_settings(MEDIA_ROOT=tmp_path):
        membership = MembershipFactory()
        client.force_login(membership.user)

        # 1. SVG file rejected.
        svg_file = SimpleUploadedFile(
            "evil.svg",
            b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
            content_type="image/svg+xml",
        )
        resp = client.post(
            reverse("statuspages:manage"),
            {
                "title": "Test Co",
                "slug": "test-co",
                "accent_color": "#6d28d9",
                "is_published": "on",
                "logo": svg_file,
            },
        )
        assert resp.status_code == 200
        assert "SVG" in resp.content.decode()

        # 2. Fake PNG (plain text bytes) rejected by Pillow verification.
        fake_png = SimpleUploadedFile(
            "fake.png",
            b"not actually an image",
            content_type="image/png",
        )
        resp_fake = client.post(
            reverse("statuspages:manage"),
            {
                "title": "Test Co",
                "slug": "test-co",
                "accent_color": "#6d28d9",
                "is_published": "on",
                "logo": fake_png,
            },
        )
        assert resp_fake.status_code == 200
        assert "valid PNG, JPEG, or WebP" in resp_fake.content.decode()

        # 3. Oversized (> 1 MB) rejected.
        oversized = SimpleUploadedFile(
            "huge.png",
            b"\x89PNG\r\n\x1a\n" + b"0" * (1024 * 1024 + 10),
            content_type="image/png",
        )
        resp_big = client.post(
            reverse("statuspages:manage"),
            {
                "title": "Test Co",
                "slug": "test-co",
                "accent_color": "#6d28d9",
                "is_published": "on",
                "logo": oversized,
            },
        )
        assert resp_big.status_code == 200
        assert "1 MB or smaller" in resp_big.content.decode()

        # 4. Out-of-bounds dimensions (8x8) rejected.
        tiny_img = SimpleUploadedFile(
            "tiny.png",
            _make_image_bytes(fmt="PNG", size=(8, 8)),
            content_type="image/png",
        )
        resp_tiny = client.post(
            reverse("statuspages:manage"),
            {
                "title": "Test Co",
                "slug": "test-co",
                "accent_color": "#6d28d9",
                "is_published": "on",
                "logo": tiny_img,
            },
        )
        assert resp_tiny.status_code == 200
        assert "dimensions must be between" in resp_tiny.content.decode()

        # 5. Low-contrast colour automatically darkened on submit.
        resp_light = client.post(
            reverse("statuspages:manage"),
            {
                "title": "Test Co",
                "slug": "test-co",
                "accent_color": "#fef08a",
                "is_published": "on",
            },
        )
        assert resp_light.status_code == 302
        page = StatusPage.objects.get(organization=membership.organization)
        assert page.accent_color != "#fef08a"
        assert contrast_ratio_on_white(page.accent_color) >= 4.5

        # 6. Invalid hex colour rejected.
        resp_bad_color = client.post(
            reverse("statuspages:manage"),
            {
                "title": "Test Co",
                "slug": "test-co",
                "accent_color": "not-a-hex",
                "is_published": "on",
            },
        )
        assert resp_bad_color.status_code == 200
        assert "6-digit hex" in resp_bad_color.content.decode()

        # 7. Media endpoint blocks non-UUID / traversal filenames.
        assert client.get("/media/statuspage_logos/evil.svg").status_code == 404
        assert client.get("/media/statuspage_logos/..%2Fsettings.py").status_code == 404
