"""
Template tags and filters for StatusKit UI.

Outline icon paths follow the Lucide icon set (ISC License,
Copyright (c) for portions of Lucide are held by Cole Bemis 2013-2022 as part
of Feather (MIT). All other copyright (c) for Lucide are held by Lucide
Contributors 2022.).
"""

from django import template
from django.utils import timezone
from django.utils.html import escape
from django.utils.safestring import mark_safe

register = template.Library()

ICONS = {
    "activity": '<polyline points="22 12 18 12 15 21 9 3 6 12 2 12" />',
    "globe": (
        '<circle cx="12" cy="12" r="10" />'
        '<line x1="2" y1="12" x2="22" y2="12" />'
        '<path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 '
        '15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z" />'
    ),
    "file-search": (
        '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 '
        '2-2V8z" />'
        '<polyline points="14 2 14 8 20 8" />'
        '<circle cx="11.5" cy="14.5" r="2.5" />'
        '<line x1="13.25" y1="16.25" x2="15" y2="18" />'
    ),
    "shield": '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />',
    "plug": (
        '<path d="M12 22v-5" />'
        '<path d="M9 8V2" />'
        '<path d="M15 8V2" />'
        '<path d="M18 8v5a4 4 0 0 1-4 4h-4a4 4 0 0 1-4-4V8Z" />'
    ),
    "check-circle": (
        '<path d="M22 11.08V12a10 10 0 1 1-5.93-9.14" />'
        '<polyline points="22 4 12 14.01 9 11.01" />'
    ),
    "alert-triangle": (
        '<path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 '
        '1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z" />'
        '<line x1="12" y1="9" x2="12" y2="13" />'
        '<line x1="12" y1="17" x2="12.01" y2="17" />'
    ),
    "x-circle": (
        '<circle cx="12" cy="12" r="10" />'
        '<line x1="15" y1="9" x2="9" y2="15" />'
        '<line x1="9" y1="9" x2="15" y2="15" />'
    ),
    "wrench": (
        '<path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 '
        "0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 "
        '7.94-7.94l-3.76 3.76z" />'
    ),
    "pause-circle": (
        '<circle cx="12" cy="12" r="10" />'
        '<line x1="10" y1="15" x2="10" y2="9" />'
        '<line x1="14" y1="15" x2="14" y2="9" />'
    ),
    "settings": (
        '<circle cx="12" cy="12" r="3" />'
        '<path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 '
        "2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 "
        "0 0 0-1 1.51V21a2 2 0 0 1-2 2 2 2 0 0 1-2-2v-.09A1.65 1.65 0 0 0 "
        "9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 2 2 0 0 1 "
        "0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 "
        "2 0 0 1-2-2 2 2 0 0 1 2-2h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 "
        "0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06a1.65 "
        "1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 2-2 2 2 0 "
        "0 1 2 2v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06"
        "a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 "
        "1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-.09"
        'a1.65 1.65 0 0 0-1.51 1z" />'
    ),
    "plus": (
        '<line x1="12" y1="5" x2="12" y2="19" />'
        '<line x1="5" y1="12" x2="19" y2="12" />'
    ),
    "edit": (
        '<path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 '
        '2-2v-7" />'
        '<path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z" />'
    ),
    "pause": (
        '<rect x="6" y="4" width="4" height="16" />'
        '<rect x="14" y="4" width="4" height="16" />'
    ),
    "play": '<polygon points="5 3 19 12 5 21 5 3" />',
    "trash": (
        '<polyline points="3 6 5 6 21 6" />'
        '<path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 '
        '1 2-2h4a2 2 0 0 1 2 2v2" />'
    ),
    "log-out": (
        '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />'
        '<polyline points="16 17 21 12 16 7" />'
        '<line x1="21" y1="12" x2="9" y2="12" />'
    ),
    "arrow-left": (
        '<line x1="19" y1="12" x2="5" y2="12" />'
        '<polyline points="12 19 5 12 12 5" />'
    ),
    "arrow-right": (
        '<line x1="5" y1="12" x2="19" y2="12" />'
        '<polyline points="12 5 19 12 12 19" />'
    ),
    "bell": (
        '<path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9" />'
        '<path d="M13.73 21a2 2 0 0 1-3.46 0" />'
    ),
    "lock": (
        '<rect x="3" y="11" width="18" height="11" rx="2" ry="2" />'
        '<path d="M7 11V7a5 5 0 0 1 10 0v4" />'
    ),
    "layers": (
        '<polygon points="12 2 2 7 12 12 22 7 12 2" />'
        '<polyline points="2 17 12 22 22 17" />'
        '<polyline points="2 12 12 17 22 12" />'
    ),
    "server": (
        '<rect x="2" y="2" width="20" height="8" rx="2" ry="2" />'
        '<rect x="2" y="14" width="20" height="8" rx="2" ry="2" />'
        '<line x1="6" y1="6" x2="6.01" y2="6" />'
        '<line x1="6" y1="18" x2="6.01" y2="18" />'
    ),
    "refresh-cw": (
        '<polyline points="23 4 23 10 17 10" />'
        '<polyline points="1 20 1 14 7 14" />'
        '<path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 '
        '0 0 20.49 15" />'
    ),
    "menu": (
        '<line x1="3" y1="12" x2="21" y2="12" />'
        '<line x1="3" y1="6" x2="21" y2="6" />'
        '<line x1="3" y1="18" x2="21" y2="18" />'
    ),
    "x": (
        '<line x1="18" y1="6" x2="6" y2="18" />'
        '<line x1="6" y1="6" x2="18" y2="18" />'
    ),
    "clock": (
        '<circle cx="12" cy="12" r="10" />' '<polyline points="12 6 12 12 16 14" />'
    ),
    "mail": (
        '<path d="M4 4h16c1.1 0 2 .9 2 2v12c0 1.1-.9 2-2 2H4c-1.1 0-2-.9-'
        '2-2V6c0-1.1.9-2 2-2z" />'
        '<polyline points="22,6 12,13 2,6" />'
    ),
    "external-link": (
        '<path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 '
        '2-2h6" />'
        '<polyline points="15 3 21 3 21 9" />'
        '<line x1="10" y1="14" x2="21" y2="3" />'
    ),
    "calendar": (
        '<rect x="3" y="4" width="18" height="18" rx="2" ry="2" />'
        '<line x1="16" y1="2" x2="16" y2="6" />'
        '<line x1="8" y1="2" x2="8" y2="6" />'
        '<line x1="3" y1="10" x2="21" y2="10" />'
    ),
}


@register.simple_tag
def icon(name, css_class="w-5 h-5"):
    inner = ICONS.get(name, "")
    cls = escape(css_class)
    return mark_safe(
        f'<svg class="{cls} shrink-0" viewBox="0 0 24 24" fill="none" '
        f'stroke="currentColor" stroke-width="1.5" stroke-linecap="round" '
        f'stroke-linejoin="round" aria-hidden="true">{inner}</svg>'
    )


@register.simple_tag
def statuskit_logo(css_class="w-7 h-7", color="#6d28d9"):
    cls = escape(css_class)
    stroke = escape(color)
    return mark_safe(
        f'<svg class="{cls} shrink-0" viewBox="0 0 28 28" fill="none" '
        f'aria-hidden="true">'
        f'<rect x="2" y="2" width="24" height="24" rx="6" stroke="{stroke}" '
        f'stroke-width="1.75" />'
        f'<polyline points="6 14 10 14 12.5 8.5 15.5 19.5 18 14 22 14" '
        f'stroke="{stroke}" stroke-width="1.75" stroke-linecap="round" '
        f'stroke-linejoin="round" />'
        f"</svg>"
    )


@register.filter
def time_ago(value):
    if value is None:
        return "Not checked yet"
    now = timezone.now()
    seconds = max(0, int((now - value).total_seconds()))
    if seconds < 5:
        return "Just now"
    if seconds < 60:
        return f"{seconds} s ago"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes} m ago"
    hours = minutes // 60
    if hours < 24:
        return f"{hours} h ago"
    days = hours // 24
    return f"{days} d ago"


@register.filter
def format_uptime(value):
    if value is None:
        return "No data"
    if value >= 99.999:
        return "100%"
    return f"{value:.2f}%"
