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
