"""Deterministic Natural-Language Slot Extractor for Parameterized Procedure Reuse.

Closes the gap between natural-language agent queries and typed `ProcedureIR`
parameter bindings:
- Turn 1: `"Calculate revenue for North America in Q3"` + `inputs={"region": "North America", "quarter": "Q3"}`
  -> induces template `"calculate revenue for ${region} in ${quarter}"`
- Turn 2: `"Calculate revenue for Europe in Q4"`
  -> extracts `{"region": "Europe", "quarter": "Q4"}` in microseconds at 0 LLM tokens!
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any


def _coerce_value(raw: str, expected_type: str) -> Any:
    """Coerce an extracted string slot into its inferred primitive type."""
    cleaned = raw.strip().strip("\"'")
    if expected_type == "int":
        try:
            return int(cleaned.replace(",", ""))
        except ValueError:
            return cleaned
    if expected_type == "float":
        try:
            return float(cleaned.replace(",", ""))
        except ValueError:
            return cleaned
    if expected_type == "bool":
        lowered = cleaned.lower()
        if lowered in ("true", "yes", "1"):
            return True
        if lowered in ("false", "no", "0"):
            return False
    return cleaned


def _infer_type(val: Any) -> str:
    if isinstance(val, bool):
        return "bool"
    if isinstance(val, int):
        return "int"
    if isinstance(val, float):
        return "float"
    return "str"


@dataclass
class SlotSpec:
    """Metadata describing an induced parameter slot."""
    name: str
    value_type: str = "str"
    example: Any = None


@dataclass
class ParameterTemplate:
    """Compiled regex-backed template mapping NL queries to typed parameter dicts."""
    procedure_id: str
    template_text: str
    slots: list[SlotSpec] = field(default_factory=list)
    _pattern: re.Pattern[str] | None = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        if self._pattern is None and self.slots:
            self._pattern = self._compile_pattern()

    def _compile_pattern(self) -> re.Pattern[str]:
        """Build an anchored case-insensitive regex from template_text with ${param} slots."""
        parts = re.split(r"(\$\{[a-zA-Z0-9_]+\})", self.template_text)
        slot_types = {s.name: s.value_type for s in self.slots}
        regex_parts: list[str] = ["^\\s*"]
        seen_groups: set[str] = set()

        for idx, part in enumerate(parts):
            if not part:
                continue
            m = re.fullmatch(r"\$\{([a-zA-Z0-9_]+)\}", part)
            if m:
                name = m.group(1)
                vtype = slot_types.get(name, "str")
                # Check if this is the trailing slot (no non-empty literal follows)
                has_trailing_literal = any(bool(p) for p in parts[idx + 1 :])
                if vtype == "int":
                    inner = r"-?\d[\d,]*"
                elif vtype == "float":
                    inner = r"-?\d[\d,]*(?:\.\d+)?"
                else:
                    inner = r".+?" if has_trailing_literal else r".+"

                if name in seen_groups:
                    regex_parts.append(f"(?P={name})")
                else:
                    seen_groups.add(name)
                    regex_parts.append(f"(?P<{name}>{inner})")
            else:
                # Collapse runs of whitespace in literal anchors to flexible \s+
                escaped = re.escape(part)
                escaped = re.sub(r"(?:\\\s)+", r"\\s+", escaped)
                regex_parts.append(escaped)

        regex_parts.append(r"\s*$")
        return re.compile("".join(regex_parts), re.IGNORECASE | re.DOTALL)

    def extract(self, query: str) -> dict[str, Any] | None:
        """Extract slot values from an unseen natural-language query."""
        if not self._pattern:
            return {} if query.strip().lower() == self.template_text.strip().lower() else None
        match = self._pattern.match(query.strip())
        if not match:
            return None
        slot_types = {s.name: s.value_type for s in self.slots}
        extracted: dict[str, Any] = {}
        for name, raw_val in match.groupdict().items():
            if raw_val is None:
                return None
            extracted[name] = _coerce_value(raw_val, slot_types.get(name, "str"))
        return extracted

    def render(self, inputs: dict[str, Any]) -> str:
        """Render the template back into a normalized string with concrete inputs."""
        rendered = self.template_text
        for k, v in inputs.items():
            rendered = rendered.replace(f"${{{k}}}", str(v))
        return rendered


class SlotExtractor:
    """Induces and matches parameterized NL intent templates without LLM calls."""

    def __init__(self) -> None:
        self._templates: dict[str, ParameterTemplate] = {}

    def induce_template(
        self,
        procedure_id: str,
        intent_text: str,
        inputs: dict[str, Any],
    ) -> ParameterTemplate:
        """Induce a ParameterTemplate by replacing input literals in intent_text."""
        if not inputs:
            return ParameterTemplate(
                procedure_id=procedure_id,
                template_text=intent_text.strip(),
                slots=[],
            )

        working = intent_text.strip()
        slots: list[SlotSpec] = []

        # Replace longest string/scalar values first to prevent partial substring shadowing
        sorted_items = sorted(
            inputs.items(),
            key=lambda kv: len(str(kv[1])),
            reverse=True,
        )

        for name, val in sorted_items:
            if val is None:
                continue
            val_str = str(val).strip()
            if not val_str:
                continue
            # Match case-insensitively with word boundaries for short numeric/token values
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                pattern = re.compile(rf"(?<!\w){re.escape(val_str)}(?!\w)", re.IGNORECASE)
            else:
                pattern = re.compile(re.escape(val_str), re.IGNORECASE)

            if pattern.search(working):
                working = pattern.sub(f"${{{name}}}", working, count=1)
                slots.append(SlotSpec(name=name, value_type=_infer_type(val), example=val))

        tpl = ParameterTemplate(
            procedure_id=procedure_id,
            template_text=working,
            slots=slots,
        )
        self._templates[procedure_id] = tpl
        return tpl

    def register(self, template: ParameterTemplate) -> None:
        """Register an existing ParameterTemplate."""
        self._templates[template.procedure_id] = template

    def match(self, query: str) -> tuple[ParameterTemplate, dict[str, Any]] | None:
        """Find the first matching template and extract its parameters."""
        for tpl in self._templates.values():
            if not tpl.slots:
                continue
            extracted = tpl.extract(query)
            if extracted is not None:
                return tpl, extracted
        return None

    def get(self, procedure_id: str) -> ParameterTemplate | None:
        return self._templates.get(procedure_id)
