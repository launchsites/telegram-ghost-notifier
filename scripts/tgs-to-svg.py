#!/usr/bin/env python3
from __future__ import annotations

import gzip
import json
import math
import sys
import xml.sax.saxutils
from pathlib import Path
from typing import Any


def value(node: Any, default: Any = None) -> Any:
    if isinstance(node, dict) and "k" in node:
        return node["k"]
    return node if node is not None else default


def point(raw: Any, default: tuple[float, float] = (0.0, 0.0)) -> tuple[float, float]:
    raw_value = value(raw)
    if isinstance(raw_value, list) and len(raw_value) >= 2:
        return float(raw_value[0]), float(raw_value[1])
    return default


def transform_from_item(item: dict[str, Any]) -> str:
    anchor = point(item.get("a"), (0.0, 0.0))
    position = point(item.get("p"), (0.0, 0.0))
    scale = point(item.get("s"), (100.0, 100.0))
    rotation = float(value(item.get("r"), 0.0) or 0.0)

    transforms = []
    if position != (0.0, 0.0):
        transforms.append(f"translate({position[0]:.6g} {position[1]:.6g})")
    if not math.isclose(rotation, 0.0):
        transforms.append(f"rotate({rotation:.6g})")
    if not math.isclose(scale[0], 100.0) or not math.isclose(scale[1], 100.0):
        transforms.append(f"scale({scale[0] / 100.0:.8g} {scale[1] / 100.0:.8g})")
    if anchor != (0.0, 0.0):
        transforms.append(f"translate({-anchor[0]:.6g} {-anchor[1]:.6g})")
    return " ".join(transforms)


def color_from_fill(item: dict[str, Any]) -> str:
    rgba = value(item.get("c"), [1, 1, 1, 1])
    if not isinstance(rgba, list) or len(rgba) < 3:
        return "#ffffff"
    red, green, blue = [max(0, min(255, round(float(channel) * 255))) for channel in rgba[:3]]
    return f"#{red:02x}{green:02x}{blue:02x}"


def opacity_from_fill(item: dict[str, Any]) -> str:
    opacity = float(value(item.get("o"), 100.0) or 100.0) / 100.0
    return f"{max(0.0, min(1.0, opacity)):.6g}"


def shape_path(shape: dict[str, Any]) -> str:
    data = value(shape.get("ks"))
    if isinstance(data, dict) and "k" in data:
        data = data["k"]
    if not isinstance(data, dict):
        return ""

    vertices = data.get("v") or []
    in_tangents = data.get("i") or []
    out_tangents = data.get("o") or []
    closed = bool(data.get("c"))
    if not vertices:
        return ""

    def xy(raw: Any) -> tuple[float, float]:
        return float(raw[0]), float(raw[1])

    path = []
    start = xy(vertices[0])
    path.append(f"M {start[0]:.6g} {start[1]:.6g}")

    segment_count = len(vertices) if closed else len(vertices) - 1
    for index in range(segment_count):
        next_index = (index + 1) % len(vertices)
        current = xy(vertices[index])
        target = xy(vertices[next_index])
        out_tangent = xy(out_tangents[index])
        in_tangent = xy(in_tangents[next_index])

        control_1 = (current[0] + out_tangent[0], current[1] + out_tangent[1])
        control_2 = (target[0] + in_tangent[0], target[1] + in_tangent[1])
        path.append(
            "C "
            f"{control_1[0]:.6g} {control_1[1]:.6g} "
            f"{control_2[0]:.6g} {control_2[1]:.6g} "
            f"{target[0]:.6g} {target[1]:.6g}"
        )

    if closed:
        path.append("Z")
    return " ".join(path)


def render_items(items: list[dict[str, Any]], inherited_fill: str = "#ffffff", inherited_opacity: str = "1") -> str:
    fill = inherited_fill
    opacity = inherited_opacity
    output = []

    for item in items:
        item_type = item.get("ty")
        if item.get("hd"):
            continue
        if item_type == "fl":
            fill = color_from_fill(item)
            opacity = opacity_from_fill(item)
        elif item_type == "sh":
            path = shape_path(item)
            if path:
                output.append(f'<path d="{path}" fill="{fill}" fill-opacity="{opacity}"/>')
        elif item_type == "gr":
            child_items = item.get("it") or []
            transform_item = next((child for child in child_items if child.get("ty") == "tr"), None)
            children = [child for child in child_items if child.get("ty") != "tr"]
            rendered = render_items(children, fill, opacity)
            transform = transform_from_item(transform_item or {})
            if rendered and transform:
                output.append(f'<g transform="{transform}">{rendered}</g>')
            elif rendered:
                output.append(rendered)

    return "".join(output)


def convert(input_path: Path, output_path: Path) -> None:
    with gzip.open(input_path, "rt", encoding="utf-8") as handle:
        lottie = json.load(handle)

    width = int(lottie.get("w") or 512)
    height = int(lottie.get("h") or 512)
    body = []

    for layer in lottie.get("layers") or []:
        if layer.get("hd"):
            continue
        rendered = render_items(layer.get("shapes") or [])
        transform = transform_from_item(layer.get("ks") or {})
        if rendered and transform:
            body.append(f'<g transform="{transform}">{rendered}</g>')
        elif rendered:
            body.append(rendered)

    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">'
        f'{"".join(body)}</svg>\n'
    )
    output_path.write_text(svg, encoding="utf-8")


def main() -> int:
    if len(sys.argv) != 3:
        print("Usage: tgs-to-svg.py input.tgs output.svg", file=sys.stderr)
        return 2
    convert(Path(sys.argv[1]), Path(sys.argv[2]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
