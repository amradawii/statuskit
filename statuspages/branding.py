import re

from django.core.exceptions import ValidationError
from PIL import Image, UnidentifiedImageError

MAX_LOGO_BYTES = 1024 * 1024  # 1 MB
MIN_LOGO_DIMENSION = 16
MAX_LOGO_DIMENSION = 2048
ALLOWED_IMAGE_FORMATS = {"PNG", "JPEG", "WEBP"}
HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
DEFAULT_ACCENT_COLOR = "#6d28d9"
MIN_CONTRAST_RATIO = 4.5


def validate_logo_upload(uploaded_file) -> None:
    if uploaded_file is None:
        return

    if getattr(uploaded_file, "size", 0) > MAX_LOGO_BYTES:
        raise ValidationError("Logo file must be 1 MB or smaller.")

    name = (getattr(uploaded_file, "name", "") or "").lower()
    if name.endswith(".svg") or name.endswith(".svgz"):
        raise ValidationError(
            "SVG files are not allowed. Upload a PNG, JPEG, or WebP image."
        )

    pos = uploaded_file.tell() if hasattr(uploaded_file, "tell") else 0
    try:
        uploaded_file.seek(0)
        with Image.open(uploaded_file) as img:
            fmt = (img.format or "").upper()
            width, height = img.size
            img.verify()
    except (UnidentifiedImageError, OSError, SyntaxError) as exc:
        raise ValidationError(
            "Upload a valid PNG, JPEG, or WebP image (SVG is not allowed)."
        ) from exc
    finally:
        if hasattr(uploaded_file, "seek"):
            uploaded_file.seek(pos)

    if fmt not in ALLOWED_IMAGE_FORMATS:
        raise ValidationError(
            "Logo must be a PNG, JPEG, or WebP image (SVG is not allowed)."
        )

    if (
        width < MIN_LOGO_DIMENSION
        or height < MIN_LOGO_DIMENSION
        or width > MAX_LOGO_DIMENSION
        or height > MAX_LOGO_DIMENSION
    ):
        raise ValidationError(
            f"Logo dimensions must be between {MIN_LOGO_DIMENSION}x"
            f"{MIN_LOGO_DIMENSION} and {MAX_LOGO_DIMENSION}x"
            f"{MAX_LOGO_DIMENSION} pixels."
        )


def normalize_hex_color(value: str) -> str:
    raw = (value or "").strip()
    if not raw:
        return DEFAULT_ACCENT_COLOR
    if not raw.startswith("#"):
        raw = f"#{raw}"
    if not HEX_COLOR_RE.match(raw):
        raise ValidationError("Enter a 6-digit hex colour such as #6d28d9.")
    return raw.lower()


def _hex_to_rgb(hex_color: str):
    cleaned = hex_color.lstrip("#")
    return tuple(int(cleaned[i : i + 2], 16) for i in (0, 2, 4))


def _rgb_to_hex(r: int, g: int, b: int) -> str:
    return (
        f"#{max(0, min(255, r)):02x}{max(0, min(255, g)):02x}{max(0, min(255, b)):02x}"
    )


def _relative_luminance(rgb) -> float:
    channels = []
    for val in rgb:
        srgb = val / 255.0
        if srgb <= 0.03928:
            channels.append(srgb / 12.92)
        else:
            channels.append(((srgb + 0.055) / 1.055) ** 2.4)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def contrast_ratio_on_white(hex_color: str) -> float:
    lum = _relative_luminance(_hex_to_rgb(hex_color))
    return round((1.0 + 0.05) / (lum + 0.05), 2)


def ensure_accessible_accent_color(
    hex_color: str, *, min_ratio: float = MIN_CONTRAST_RATIO
):
    """Return (hex_color, was_adjusted, contrast_ratio) meeting WCAG AA on white."""
    normalized = normalize_hex_color(hex_color)
    ratio = contrast_ratio_on_white(normalized)
    if ratio >= min_ratio:
        return normalized, False, ratio

    r, g, b = _hex_to_rgb(normalized)
    # Binary-search brightness scale in [0, 1] preserving hue.
    low = 0.0
    high = 1.0
    best = "#1c1917"
    best_ratio = contrast_ratio_on_white(best)

    for _ in range(24):
        mid = (low + high) / 2.0
        candidate = _rgb_to_hex(
            int(round(r * mid)), int(round(g * mid)), int(round(b * mid))
        )
        cand_ratio = contrast_ratio_on_white(candidate)
        if cand_ratio >= min_ratio:
            best = candidate
            best_ratio = cand_ratio
            low = mid
        else:
            high = mid

    return best, True, best_ratio
