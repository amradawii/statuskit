import math


def build_sparkline_data(values, width=108, height=28, max_points=36):
    """Build SVG polyline coordinates for a compact 24-hour response sparkline."""
    cleaned = [int(v) for v in values if v is not None]
    if not cleaned:
        return {
            "has_data": False,
            "points": "",
            "width": width,
            "height": height,
            "min_ms": None,
            "max_ms": None,
        }

    if len(cleaned) > max_points:
        step = len(cleaned) / max_points
        sampled = [cleaned[int(i * step)] for i in range(max_points - 1)]
        sampled.append(cleaned[-1])
        cleaned = sampled

    if len(cleaned) == 1:
        mid_y = round(height / 2, 1)
        return {
            "has_data": True,
            "points": f"2,{mid_y} {width - 2},{mid_y}",
            "width": width,
            "height": height,
            "min_ms": cleaned[0],
            "max_ms": cleaned[0],
        }

    min_v = min(cleaned)
    max_v = max(cleaned)
    span = max(1, max_v - min_v)
    pad_x = 2.0
    pad_y = 3.0
    usable_w = width - 2 * pad_x
    usable_h = height - 2 * pad_y

    coords = []
    count = len(cleaned)
    for idx, val in enumerate(cleaned):
        x = pad_x + (idx / (count - 1)) * usable_w
        if max_v == min_v:
            y = height / 2
        else:
            y = pad_y + usable_h - ((val - min_v) / span) * usable_h
        coords.append(f"{x:.1f},{y:.1f}")

    return {
        "has_data": True,
        "points": " ".join(coords),
        "width": width,
        "height": height,
        "min_ms": min_v,
        "max_ms": max_v,
    }


def build_response_chart_data(
    samples,
    *,
    range_key="24h",
    width=760,
    height=220,
    max_points=60,
):
    """Build hand-written SVG chart coordinates, grid ticks, and summary stats."""
    cleaned = [(ts, int(ms)) for ts, ms in samples if ms is not None]
    if not cleaned:
        return {
            "has_data": False,
            "range_key": range_key,
            "width": width,
            "height": height,
            "polyline": "",
            "dots": [],
            "y_ticks": [],
            "x_labels": [],
            "avg_ms": None,
            "p95_ms": None,
            "min_ms": None,
            "max_ms": None,
        }

    all_values = sorted(ms for _, ms in cleaned)
    avg_ms = int(round(sum(all_values) / len(all_values)))
    p95_idx = min(len(all_values) - 1, math.ceil(0.95 * len(all_values)) - 1)
    p95_ms = all_values[p95_idx]
    min_ms = all_values[0]
    max_ms = all_values[-1]

    # Downsample by bucket average if there are many points.
    if len(cleaned) > max_points:
        bucket_size = len(cleaned) / max_points
        bucketed = []
        for idx in range(max_points):
            start_i = int(idx * bucket_size)
            end_i = int((idx + 1) * bucket_size)
            chunk = cleaned[start_i:end_i] or [cleaned[-1]]
            mid_ts = chunk[len(chunk) // 2][0]
            avg_chunk = int(round(sum(v for _, v in chunk) / len(chunk)))
            bucketed.append((mid_ts, avg_chunk))
        plot_points = bucketed
    else:
        plot_points = cleaned

    pad_left = 54.0
    pad_right = 16.0
    pad_top = 16.0
    pad_bottom = 32.0
    plot_w = width - pad_left - pad_right
    plot_h = height - pad_top - pad_bottom

    y_max = max(50, int(math.ceil(max_ms * 1.15 / 10.0) * 10))
    y_ticks = []
    for fraction in (0.0, 0.5, 1.0):
        tick_val = int(round(y_max * fraction))
        y_pos = pad_top + plot_h - fraction * plot_h
        y_ticks.append(
            {"value": tick_val, "label": f"{tick_val} ms", "y": round(y_pos, 1)}
        )

    time_fmt = "%H:%M" if range_key == "24h" else "%b %d"
    coords = []
    dots = []
    count = len(plot_points)
    for idx, (ts, ms) in enumerate(plot_points):
        if count == 1:
            x = pad_left + plot_w / 2.0
        else:
            x = pad_left + (idx / (count - 1)) * plot_w
        y = pad_top + plot_h - (min(ms, y_max) / y_max) * plot_h
        x_r = round(x, 1)
        y_r = round(y, 1)
        coords.append(f"{x_r},{y_r}")
        dots.append(
            {
                "x": x_r,
                "y": y_r,
                "ms": ms,
                "label": ts.strftime("%Y-%m-%d %H:%M UTC"),
            }
        )

    label_indices = sorted(
        {
            0,
            count // 3,
            (2 * count) // 3,
            count - 1,
        }
    )
    x_labels = []
    for idx in label_indices:
        ts, _ = plot_points[idx]
        x = (
            pad_left + plot_w / 2.0
            if count == 1
            else pad_left + (idx / (count - 1)) * plot_w
        )
        anchor = "middle"
        if idx == 0 and count > 1:
            anchor = "start"
        elif idx == count - 1 and count > 1:
            anchor = "end"
        x_labels.append(
            {
                "x": round(x, 1),
                "y": height - 8,
                "text": ts.strftime(time_fmt),
                "anchor": anchor,
            }
        )

    return {
        "has_data": True,
        "range_key": range_key,
        "width": width,
        "height": height,
        "pad_left": pad_left,
        "pad_right": width - pad_right,
        "polyline": " ".join(coords),
        "dots": dots,
        "y_ticks": y_ticks,
        "x_labels": x_labels,
        "avg_ms": avg_ms,
        "p95_ms": p95_ms,
        "min_ms": min_ms,
        "max_ms": max_ms,
    }
