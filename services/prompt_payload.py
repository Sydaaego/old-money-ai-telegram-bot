from __future__ import annotations

import re
from dataclasses import dataclass

PROMPT_MARKER_RE = re.compile(r"^\[(?P<key>[a-zA-Z0-9_]+):(?P<value>[^\]]+)\]$")
KNOWN_PROMPT_MARKERS = frozenset(
    {
        "telegram_file_id",
        "webapp_upload_token",
        "webapp_template_slug",
        "flow_origin",
        "prompt_template_category",
        "prompt_template_id",
        "provider_prompt_type",
        "source_generation_id",
    }
)


@dataclass(frozen=True, slots=True)
class ParsedPromptMarkers:
    markers: dict[str, str]
    clean_prompt_text: str | None


def parse_prompt_markers(prompt_text: str | None) -> ParsedPromptMarkers:
    if not prompt_text:
        return ParsedPromptMarkers(markers={}, clean_prompt_text=None)

    marker_map: dict[str, str] = {}
    lines = prompt_text.splitlines()
    while lines:
        current_line = lines[0].strip()
        match = PROMPT_MARKER_RE.match(current_line)
        if match is None:
            break
        marker_key = (match.group("key") or "").strip()
        marker_value = (match.group("value") or "").strip()
        if marker_key not in KNOWN_PROMPT_MARKERS:
            break
        if not marker_key or not marker_value:
            break
        marker_map[marker_key] = marker_value
        lines.pop(0)

    clean_prompt = "\n".join(lines).strip() or None
    return ParsedPromptMarkers(markers=marker_map, clean_prompt_text=clean_prompt)


def compose_prompt_text(*, clean_prompt_text: str | None, markers: dict[str, str | int | None]) -> str:
    marker_lines: list[str] = []
    for marker_key, marker_value in markers.items():
        if marker_key not in KNOWN_PROMPT_MARKERS:
            continue
        if marker_value is None:
            continue
        normalized = str(marker_value).strip()
        if not normalized:
            continue
        marker_lines.append(f"[{marker_key}:{normalized}]")

    prompt_body = (clean_prompt_text or "").strip()
    if marker_lines and prompt_body:
        return "\n".join([*marker_lines, prompt_body])
    if marker_lines:
        return "\n".join(marker_lines)
    return prompt_body
