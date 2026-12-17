"""WCAG 2.1 AA contrast, accessibility, and asset hygiene verifier for web/."""

from __future__ import annotations

import math
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
WEB_DIR = ROOT_DIR / "web"

RGBA = tuple[float, float, float, float]
RGB = tuple[float, float, float]

NAMED_COLORS: dict[str, RGBA] = {
    "white": (255.0, 255.0, 255.0, 1.0),
    "black": (0.0, 0.0, 0.0, 1.0),
    "transparent": (0.0, 0.0, 0.0, 0.0),
}

EXTERNAL_URL_RE = re.compile(r"""https?://[^\s"'`<>)]+""", re.IGNORECASE)
SVG_NS_URL = "http://www.w3.org/2000/svg"
ALLOWED_JS_API_PREFIXES = (
    "https://api.metatft.com/public/profile/",
    "https://api.metatft.com/public/search/",
    "https://api-hc.metatft.com/",
    "https://matches3.metatft.com/",
    "https://matches2.metatft.com/",
    "https://matches1.metatft.com/",
    "https://ddragon.leagueoflegends.com/",
    "https://data.metatft.com/",
    "https://cdn.metatft.com/",
    "https://raw.communitydragon.org/",
    "https://tft-live-guide-api.onrender.com",
)
DISALLOWED_JS_URL_PREFIXES = (
    "https://raw.communitydragon.org/latest/cdragon/tft",
    "http://raw.communitydragon.org/latest/cdragon/tft",
)


def strip_css_comments(css_text: str) -> str:
    """Remove /* ... */ comments from CSS source."""
    return re.sub(r"/\*.*?\*/", "", css_text, flags=re.DOTALL)


def split_css_blocks(css_text: str) -> list[tuple[str, str]]:
    """Extract selector -> declaration body pairs (including inside @media blocks)."""
    blocks: list[tuple[str, str]] = []
    i = 0
    n = len(css_text)
    while i < n:
        brace = css_text.find("{", i)
        if brace == -1:
            break
        selector = css_text[i:brace].strip()
        depth = 1
        j = brace + 1
        while j < n and depth > 0:
            if css_text[j] == "{":
                depth += 1
            elif css_text[j] == "}":
                depth -= 1
            j += 1
        body = css_text[brace + 1 : j - 1]
        if selector.startswith(("@media", "@supports")):
            blocks.extend(split_css_blocks(body))
        else:
            blocks.append((selector, body))
        i = j
    return blocks


def parse_declarations(body: str) -> dict[str, str]:
    """Parse CSS declarations in a block body into {prop: value}."""
    decls: dict[str, str] = {}
    for stmt in body.split(";"):
        stmt = stmt.strip()
        if not stmt or ":" not in stmt:
            continue
        prop, val = stmt.split(":", 1)
        decls[prop.strip().lower()] = val.strip()
    return decls


def parse_css_variables(css_text: str) -> dict[str, str]:
    """Extract CSS custom properties from :root and dark-theme blocks."""
    cleaned = strip_css_comments(css_text)
    variables: dict[str, str] = {}
    for selector, body in split_css_blocks(cleaned):
        sel_norm = " ".join(selector.split())
        if any(
            token in sel_norm
            for token in (":root", '[data-theme="dark"]', "[data-theme='dark']", "html", "body")
        ):
            for prop, val in parse_declarations(body).items():
                if prop.startswith("--"):
                    variables[prop] = val
    return variables


def _parse_channel(part: str) -> float:
    part = part.strip()
    if part.endswith("%"):
        return max(0.0, min(255.0, float(part[:-1]) * 2.55))
    return max(0.0, min(255.0, float(part)))


def _parse_alpha(part: str) -> float:
    part = part.strip()
    if part.endswith("%"):
        return max(0.0, min(1.0, float(part[:-1]) / 100.0))
    return max(0.0, min(1.0, float(part)))


def resolve_var_expr(expr: str, variables: dict[str, str], depth: int = 0) -> str:
    """Recursively resolve var(--name, fallback) references in a CSS value."""
    if depth > 12 or "var(" not in expr:
        return expr

    def _replace(match: re.Match[str]) -> str:
        inner = match.group(1)
        if "," in inner:
            name, fallback = inner.split(",", 1)
        else:
            name, fallback = inner, ""
        name = name.strip()
        if name in variables:
            return resolve_var_expr(variables[name], variables, depth + 1)
        return resolve_var_expr(fallback.strip(), variables, depth + 1)

    pattern = re.compile(r"var\(([^()]+)\)")
    prev = None
    cur = expr
    while prev != cur and depth < 12:
        prev = cur
        cur = pattern.sub(_replace, cur)
        depth += 1
    return cur


def _split_mix_component(part: str) -> tuple[str, float | None]:
    tokens = part.strip().rsplit(" ", 1)
    if len(tokens) == 2 and tokens[1].endswith("%"):
        try:
            return tokens[0].strip(), float(tokens[1][:-1]) / 100.0
        except ValueError:
            pass
    return part.strip(), None


def _normalize_mix_weights(p1: float | None, p2: float | None) -> tuple[float, float]:
    if p1 is not None and p2 is not None:
        total = p1 + p2
        return (p1 / total, p2 / total) if total > 0 else (0.5, 0.5)
    if p1 is not None:
        return (p1, 1.0 - p1)
    if p2 is not None:
        return (1.0 - p2, p2)
    return (0.5, 0.5)


def parse_color(value: str, variables: dict[str, str]) -> RGBA | None:
    """Parse hex, rgb/rgba, named color, or color-mix(in srgb, ...) to RGBA."""
    resolved = resolve_var_expr(value.strip(), variables).strip()
    low = resolved.lower()
    if low in NAMED_COLORS:
        return NAMED_COLORS[low]

    if low.startswith("#"):
        hex_part = low[1:]
        if len(hex_part) == 3:
            r, g, b = (int(ch * 2, 16) for ch in hex_part)
            return (float(r), float(g), float(b), 1.0)
        if len(hex_part) == 4:
            r, g, b, a = (int(ch * 2, 16) for ch in hex_part)
            return (float(r), float(g), float(b), a / 255.0)
        if len(hex_part) == 6:
            r = int(hex_part[0:2], 16)
            g = int(hex_part[2:4], 16)
            b = int(hex_part[4:6], 16)
            return (float(r), float(g), float(b), 1.0)
        if len(hex_part) == 8:
            r = int(hex_part[0:2], 16)
            g = int(hex_part[2:4], 16)
            b = int(hex_part[4:6], 16)
            a = int(hex_part[6:8], 16) / 255.0
            return (float(r), float(g), float(b), a)
        return None

    rgb_match = re.fullmatch(r"rgba?\((.+)\)", low)
    if rgb_match:
        inner = rgb_match.group(1).replace("/", ",")
        parts = [p for p in re.split(r"[\s,]+", inner.strip()) if p]
        if len(parts) == 3:
            return (_parse_channel(parts[0]), _parse_channel(parts[1]), _parse_channel(parts[2]), 1.0)
        if len(parts) == 4:
            return (
                _parse_channel(parts[0]),
                _parse_channel(parts[1]),
                _parse_channel(parts[2]),
                _parse_alpha(parts[3]),
            )
        return None

    mix_match = re.fullmatch(r"color-mix\(\s*in\s+srgb\s*,\s*(.+)\)", low)
    if mix_match:
        parts = [p.strip() for p in mix_match.group(1).split(",")]
        if len(parts) == 2:
            c1, p1 = _split_mix_component(parts[0])
            c2, p2 = _split_mix_component(parts[1])
            rgba1 = parse_color(c1, variables)
            rgba2 = parse_color(c2, variables)
            if rgba1 and rgba2:
                w1, w2 = _normalize_mix_weights(p1, p2)
                return (
                    rgba1[0] * w1 + rgba2[0] * w2,
                    rgba1[1] * w1 + rgba2[1] * w2,
                    rgba1[2] * w1 + rgba2[2] * w2,
                    rgba1[3] * w1 + rgba2[3] * w2,
                )
    return None


def composite_over(fg: RGBA, bg: RGB) -> RGB:
    """Alpha-composite foreground RGBA over opaque background RGB."""
    a = max(0.0, min(1.0, fg[3]))
    return (
        fg[0] * a + bg[0] * (1.0 - a),
        fg[1] * a + bg[1] * (1.0 - a),
        fg[2] * a + bg[2] * (1.0 - a),
    )


def relative_luminance(rgb: RGB) -> float:
    """Compute WCAG 2.1 relative luminance for an sRGB color."""
    channels = []
    for channel in rgb:
        s = max(0.0, min(1.0, channel / 255.0))
        lin = s / 12.92 if s <= 0.04045 else math.pow((s + 0.055) / 1.055, 2.4)
        channels.append(lin)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def contrast_ratio(c1: RGB, c2: RGB) -> float:
    """Compute WCAG 2.1 contrast ratio between two opaque RGB colors."""
    l1 = relative_luminance(c1)
    l2 = relative_luminance(c2)
    lighter = max(l1, l2)
    darker = min(l1, l2)
    return (lighter + 0.05) / (darker + 0.05)


class HtmlAuditor(HTMLParser):
    """Collect elements, landmarks, interactive controls, images, and external URLs."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.html_lang: str | None = None
        self.has_viewport = False
        self.has_main = False
        self.has_header = False
        self.sections: list[dict[str, Any]] = []
        self.interactive: list[dict[str, Any]] = []
        self.labels_for: set[str] = set()
        self.images: list[dict[str, Any]] = []
        self.external_urls: list[str] = []
        self._open_control: dict[str, Any] | None = None
        self._control_depth = 0
        self._label_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        tag = tag.lower()

        for attr_name, attr_val in attr_map.items():
            if attr_name in {"src", "href", "poster", "data-src"}:
                for url in EXTERNAL_URL_RE.findall(attr_val):
                    if not url.startswith(SVG_NS_URL):
                        self.external_urls.append(f"{tag}[{attr_name}]={url}")

        if tag == "html":
            self.html_lang = attr_map.get("lang")
        elif tag == "meta" and attr_map.get("name", "").lower() == "viewport":
            self.has_viewport = True
        elif tag == "main":
            self.has_main = True
        elif tag == "header":
            self.has_header = True
        elif tag == "section":
            self.sections.append(attr_map)
        elif tag == "label":
            self._label_depth += 1
            if attr_map.get("for"):
                self.labels_for.add(attr_map["for"])
        elif tag == "img":
            self.images.append(attr_map)

        if tag in {"button", "input", "select", "textarea"} or attr_map.get("role") == "dialog":
            record = {
                "tag": tag,
                "attrs": attr_map,
                "text": "",
                "wrapped_in_label": self._label_depth > 0,
            }
            self.interactive.append(record)
            if tag == "button":
                self._open_control = record
                self._control_depth = 1
        elif self._open_control is not None:
            self._control_depth += 1

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag == "label" and self._label_depth > 0:
            self._label_depth -= 1
        if self._open_control is not None:
            self._control_depth -= 1
            if self._control_depth <= 0:
                self._open_control = None

    def handle_data(self, data: str) -> None:
        if self._open_control is not None:
            self._open_control["text"] += data


def _extract_img_tags_from_js(js_text: str) -> list[str]:
    """Find <img ...> HTML template snippets inside JS source."""
    return re.findall(r"<img\b[^>]*>", js_text, flags=re.IGNORECASE | re.DOTALL)


def audit_styles(
    css_path: Path,
    *,
    base_variables: dict[str, str] | None = None,
) -> list[str]:
    """Verify WCAG AA color contrast ratios in a stylesheet."""
    errors: list[str] = []
    if not css_path.exists():
        return [f"Missing stylesheet: {css_path}"]

    css_text = css_path.read_text(encoding="utf-8")
    for url in EXTERNAL_URL_RE.findall(css_text):
        if not url.startswith(SVG_NS_URL):
            errors.append(f"External URL found in {css_path.name}: {url}")

    if "data:image/" in css_text.lower():
        errors.append(f"Synthetic data:image URI found in {css_path.name}")

    own_variables = parse_css_variables(css_text)
    variables = {**(base_variables or {}), **own_variables}
    if not variables:
        return [f"No CSS custom properties found in {css_path}"]

    color_prefixes = (
        "--bg",
        "--text",
        "--fg",
        "--surface",
        "--panel",
        "--border",
        "--accent",
        "--status",
        "--cost",
        "--tier",
        "--match",
        "--c1",
        "--c2",
        "--c3",
        "--c4",
        "--c5",
        "--c6",
        "--c7",
        "--ok",
        "--warn",
        "--danger",
    )
    resolved_rgba: dict[str, RGBA] = {}
    for name, raw_val in variables.items():
        if name.startswith(color_prefixes):
            rgba = parse_color(raw_val, variables)
            if rgba is not None:
                resolved_rgba[name] = rgba

    bg_tokens = [k for k in resolved_rgba if re.match(r"^--(bg|surface|panel)", k)]
    if not bg_tokens:
        return ["No background CSS custom properties (--bg-*, --surface-*, --panel-*) found."]

    canvas_rgb: RGB = resolved_rgba.get("--bg-canvas", resolved_rgba[bg_tokens[0]])[:3]
    opaque_bgs: dict[str, RGB] = {
        bg_name: composite_over(resolved_rgba[bg_name], canvas_rgb) for bg_name in bg_tokens
    }

    # 1. All dark-surface text tokens vs every surface background (>= 4.5:1)
    surface_text_tokens = [
        k
        for k in resolved_rgba
        if (re.match(r"^--(text|fg)", k) and "on-" not in k and "inverse" not in k)
        or k in {"--accent", "--status-ok", "--status-warn", "--status-danger"}
    ]
    if not surface_text_tokens:
        errors.append("No text CSS custom properties (--text-*, --fg-*) found.")
    for txt_name in surface_text_tokens:
        txt_rgba = resolved_rgba[txt_name]
        for bg_name, bg_rgb in opaque_bgs.items():
            fg_rgb = composite_over(txt_rgba, bg_rgb)
            ratio = contrast_ratio(fg_rgb, bg_rgb)
            if ratio < 4.5:
                errors.append(
                    f"Text contrast failure: {txt_name} on {bg_name} = {ratio:.2f}:1 (< 4.50:1)"
                )

    # 2. Solid button/badge text pairings: --text-on-solid on solid fills, --text-on-accent on bright fills (>= 4.5:1)
    if "--text-on-solid" in resolved_rgba:
        fg_solid = resolved_rgba["--text-on-solid"]
        solid_bgs = [
            k
            for k in resolved_rgba
            if (k.endswith("-solid") and not k.startswith("--text")) or k.startswith("--tier-")
        ]
        for bg_name in solid_bgs:
            bg_rgb = composite_over(resolved_rgba[bg_name], canvas_rgb)
            ratio = contrast_ratio(composite_over(fg_solid, bg_rgb), bg_rgb)
            if ratio < 4.5:
                errors.append(
                    f"Solid badge text contrast failure: --text-on-solid on {bg_name} = {ratio:.2f}:1 (< 4.50:1)"
                )

    if "--text-on-accent" in resolved_rgba:
        fg_accent = resolved_rgba["--text-on-accent"]
        accent_bgs = [
            k
            for k in ("--accent", "--status-ok", "--status-warn", "--cost-1", "--cost-2", "--cost-3", "--cost-4", "--cost-5", "--cost-6", "--cost-7")
            if k in resolved_rgba
        ]
        for bg_name in accent_bgs:
            bg_rgb = composite_over(resolved_rgba[bg_name], canvas_rgb)
            ratio = contrast_ratio(composite_over(fg_accent, bg_rgb), bg_rgb)
            if ratio < 4.5:
                errors.append(
                    f"Badge text contrast failure: --text-on-accent on {bg_name} = {ratio:.2f}:1 (< 4.50:1)"
                )

    # 3. Interactive borders, focus rings, cost borders, and foreground status hues (>= 3.0:1)
    interactive_tokens = [
        k
        for k in resolved_rgba
        if re.match(r"^--(border-|accent$|status-(ok|warn|danger)$|cost-|c[1-7]$)", k)
    ]
    for tok_name in interactive_tokens:
        tok_rgba = resolved_rgba[tok_name]
        for bg_name, bg_rgb in opaque_bgs.items():
            fg_rgb = composite_over(tok_rgba, bg_rgb)
            ratio = contrast_ratio(fg_rgb, bg_rgb)
            if ratio < 3.0:
                errors.append(
                    f"Interactive border/badge contrast failure: {tok_name} on {bg_name} = {ratio:.2f}:1 (< 3.00:1)"
                )

    # 4. Direct CSS rules pairing color + background/background-color and hex border rules
    cleaned = strip_css_comments(css_text)
    for selector, body in split_css_blocks(cleaned):
        decls = parse_declarations(body)
        fg_raw = decls.get("color")
        bg_raw = decls.get("background-color") or decls.get("background")
        if fg_raw and bg_raw:
            if "gradient" not in bg_raw.lower() and "inherit" not in fg_raw.lower() and "inherit" not in bg_raw.lower():
                bg_rgba = parse_color(bg_raw, variables)
                fg_rgba = parse_color(fg_raw, variables)
                if bg_rgba is not None and fg_rgba is not None:
                    bg_rgb = composite_over(bg_rgba, canvas_rgb)
                    fg_rgb = composite_over(fg_rgba, bg_rgb)
                    ratio = contrast_ratio(fg_rgb, bg_rgb)
                    if ratio < 4.5:
                        errors.append(
                            f"CSS rule '{selector}' color ({fg_raw}) on background ({bg_raw}) = {ratio:.2f}:1 (< 4.50:1)"
                        )

        if ".hex-outer" in selector and bg_raw:
            outer_rgba = parse_color(bg_raw, variables)
            if outer_rgba is not None:
                outer_rgb = composite_over(outer_rgba, canvas_rgb)
                for hex_bg_name in ("--bg-canvas", "--bg-hex", "--bg-hex-front", "--bg-hex-back"):
                    if hex_bg_name in opaque_bgs:
                        ratio = contrast_ratio(outer_rgb, opaque_bgs[hex_bg_name])
                        if ratio < 3.0:
                            errors.append(
                                f"Hex border rule '{selector}' ({bg_raw}) vs {hex_bg_name} = {ratio:.2f}:1 (< 3.00:1)"
                            )

    return errors


def audit_html_file(html_path: Path) -> list[str]:
    """Audit a static HTML entrypoint for semantics, aria-labels, lazy images, and external URLs."""
    errors: list[str] = []
    if not html_path.exists():
        return [f"Missing HTML file: {html_path}"]

    content = html_path.read_text(encoding="utf-8")
    auditor = HtmlAuditor()
    auditor.feed(content)

    if not auditor.html_lang:
        errors.append(f"{html_path.name}: missing lang attribute on <html>")
    if not auditor.has_viewport:
        errors.append(f"{html_path.name}: missing <meta name='viewport'>")
    if not auditor.has_main:
        errors.append(f"{html_path.name}: missing <main> landmark")
    if not auditor.has_header:
        errors.append(f"{html_path.name}: missing <header> landmark")

    if auditor.external_urls:
        errors.append(f"{html_path.name}: external URLs disallowed: {auditor.external_urls}")

    for idx, sec in enumerate(auditor.sections):
        if not (sec.get("aria-label") or sec.get("aria-labelledby")):
            errors.append(f"{html_path.name}: <section> #{idx + 1} missing aria-label or aria-labelledby")

    for item in auditor.interactive:
        attrs = item["attrs"]
        tag = item["tag"]
        has_aria = bool(attrs.get("aria-label") or attrs.get("aria-labelledby"))
        ctrl_id = attrs.get("id", "")
        has_label = item["wrapped_in_label"] or (ctrl_id and ctrl_id in auditor.labels_for)
        if tag in {"input", "select", "textarea"} and attrs.get("type") != "hidden":
            if not (has_aria or has_label):
                errors.append(
                    f"{html_path.name}: <{tag}> id='{ctrl_id}' missing aria-label or <label>"
                )
        elif tag == "button":
            visible_text = item["text"].strip()
            if not (has_aria or visible_text):
                errors.append(f"{html_path.name}: <button> id='{ctrl_id}' missing accessible label")
        elif attrs.get("role") == "dialog":
            if not has_aria:
                errors.append(f"{html_path.name}: role='dialog' id='{ctrl_id}' missing aria-label or aria-labelledby")
            is_modal_container = "modal" in ctrl_id.lower() or "modal" in attrs.get("class", "").lower()
            if is_modal_container and attrs.get("aria-modal") != "true":
                errors.append(f"{html_path.name}: modal dialog id='{ctrl_id}' missing aria-modal='true'")

    if re.search(r"\bfallbackSvg\b|\bsvgFallbackCache\b", content):
        errors.append(f"{html_path.name}: synthetic fallbackSvg reference disallowed")

    for img in auditor.images:
        src = img.get("src", "")
        if EXTERNAL_URL_RE.search(src):
            errors.append(f"{html_path.name}: external <img> src disallowed: {src}")
        if src.strip().lower().startswith("data:"):
            errors.append(f"{html_path.name}: synthetic data: URI <img> src disallowed: {src[:80]}")
        if img.get("loading") != "lazy":
            errors.append(f"{html_path.name}: <img> missing loading='lazy' (src={src})")
        if not (img.get("width") and img.get("height")):
            errors.append(f"{html_path.name}: <img> missing explicit width/height (src={src})")

    return errors


def audit_js_file(
    js_path: Path,
    css_path: Path,
    *,
    require_keyboard_shortcuts: bool = True,
    check_css_cost_classes: bool = True,
) -> list[str]:
    """Audit a web JS bundle for accessible controls, keyboard handlers, lazy imgs, cost borders, and asset hygiene."""
    errors: list[str] = []
    if not js_path.exists():
        return [f"Missing JS file: {js_path}"]

    js_text = js_path.read_text(encoding="utf-8")
    css_text = css_path.read_text(encoding="utf-8") if css_path.exists() else ""

    for url in EXTERNAL_URL_RE.findall(js_text):
        low_url = url.lower()
        if any(low_url.startswith(bad) for bad in DISALLOWED_JS_URL_PREFIXES):
            errors.append(f"{js_path.name}: legacy dead external URL disallowed: {url}")
        elif not url.startswith(SVG_NS_URL) and not url.startswith(ALLOWED_JS_API_PREFIXES):
            errors.append(f"{js_path.name}: external URL disallowed: {url}")

    if re.search(r"\bfallbackSvg\b|\bsvgFallbackCache\b", js_text):
        errors.append(f"{js_path.name}: synthetic fallbackSvg / svgFallbackCache icon generator disallowed")

    if "data:image/svg+xml" in js_text.lower():
        errors.append(f"{js_path.name}: synthetic data:image/svg+xml placeholder icon disallowed")

    if "aria-label" not in js_text:
        errors.append(f"{js_path.name}: no aria-label attributes set on dynamic interactive controls")

    for idx, sec_tag in enumerate(re.findall(r"<section\b[^>]*>", js_text, flags=re.IGNORECASE), start=1):
        if "aria-label" not in sec_tag and "aria-labelledby" not in sec_tag:
            errors.append(f"{js_path.name}: dynamic <section> #{idx} missing aria-label/aria-labelledby")

    if require_keyboard_shortcuts:
        has_keyboard = any(k in js_text for k in ("keydown", "keyup", "onkeydown")) and (
            "Escape" in js_text and ("ArrowRight" in js_text or "Enter" in js_text or "Delete" in js_text)
        )
        if not has_keyboard:
            errors.append(f"{js_path.name}: missing keyboard navigation/shortcut handlers")

    img_tags = _extract_img_tags_from_js(js_text)
    if not img_tags:
        errors.append(f"{js_path.name}: no <img> templates found")
    for idx, tag in enumerate(img_tags, start=1):
        if "data:image/" in tag.lower():
            errors.append(f"{js_path.name}: <img> template #{idx} uses synthetic data:image URI: {tag[:120]}")
        if not re.search(r"""loading\s*=\s*["']lazy["']""", tag, re.IGNORECASE):
            errors.append(f"{js_path.name}: <img> template #{idx} missing loading='lazy': {tag[:120]}")
        has_w = re.search(r"""\bwidth\s*=\s*["']?\d+""", tag, re.IGNORECASE)
        has_h = re.search(r"""\bheight\s*=\s*["']?\d+""", tag, re.IGNORECASE)
        if not (has_w and has_h):
            errors.append(f"{js_path.name}: <img> template #{idx} missing explicit width/height: {tag[:120]}")
        if not re.search(r"""\balt\s*=""", tag, re.IGNORECASE):
            errors.append(f"{js_path.name}: <img> template #{idx} missing alt attribute: {tag[:120]}")

    if check_css_cost_classes:
        for cost in range(1, 8):
            cls_name = f"cost-{cost}"
            if cls_name not in css_text:
                errors.append(f"{css_path.name}: missing cost border class .{cls_name}")
        if "cost-" not in js_text and "costClass(" not in js_text:
            errors.append(f"{js_path.name}: missing dynamic cost border class helper")

    return errors


def main() -> int:
    """Run all WCAG, HTML, CSS, and JS accessibility & asset audits."""
    css_path = WEB_DIR / "styles.css"
    stats_css_path = WEB_DIR / "stats.css"
    index_path = WEB_DIR / "index.html"
    guide_path = WEB_DIR / "tft-live-guide.html"
    js_path = WEB_DIR / "app.js"
    stats_js_path = WEB_DIR / "stats_pages.js"
    explorer_js_path = WEB_DIR / "explorer.js"

    base_css_vars = parse_css_variables(css_path.read_text(encoding="utf-8")) if css_path.exists() else {}

    errors: list[str] = []
    errors.extend(audit_styles(css_path))
    if stats_css_path.exists():
        errors.extend(audit_styles(stats_css_path, base_variables=base_css_vars))
    errors.extend(audit_html_file(index_path))
    errors.extend(audit_html_file(guide_path))
    errors.extend(audit_js_file(js_path, css_path))
    if stats_js_path.exists():
        errors.extend(
            audit_js_file(
                stats_js_path,
                css_path,
                require_keyboard_shortcuts=False,
                check_css_cost_classes=False,
            )
        )
    if explorer_js_path.exists():
        errors.extend(
            audit_js_file(
                explorer_js_path,
                css_path,
                require_keyboard_shortcuts=False,
                check_css_cost_classes=False,
            )
        )
    fallback_404 = WEB_DIR / "404.html"
    if fallback_404.exists():
        content_404 = fallback_404.read_text(encoding="utf-8")
        for url in EXTERNAL_URL_RE.findall(content_404):
            if not url.startswith(SVG_NS_URL):
                errors.append(f"404.html: external URL disallowed: {url}")

    if index_path.exists() and guide_path.exists():
        if index_path.read_text(encoding="utf-8") != guide_path.read_text(encoding="utf-8"):
            errors.append("web/index.html and web/tft-live-guide.html have drifted out of sync")

    if errors:
        print(f"WCAG/UI Audit FAILED ({len(errors)} issues):", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    print(
        "WCAG/UI Audit PASSED: contrast ratios (>=4.5:1 text, >=3.0:1 interactive/borders), "
        "ARIA labels, keyboard handlers, lazy+sized+alt imgs, cost borders 1..7, "
        "0 synthetic fallbackSvg/data:image icons, index==tft-live-guide, and trusted Riot/MetaTFT/CDragon URLs only."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
