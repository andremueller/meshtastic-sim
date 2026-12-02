"""Strict JSON scenario loader."""

from __future__ import annotations

import json
import math
from pathlib import Path

from .models import Node, RadioProfile, Scenario


class ScenarioError(ValueError):
    """A scenario file is unreadable or violates the schema."""


def _fail(path: str, problem: str) -> None:
    raise ScenarioError(f"{path}: {problem}")


def _object(value: object, path: str) -> dict:
    if not isinstance(value, dict):
        _fail(path, "expected an object")
    return value


def _require_keys(
    obj: dict, path: str, required: set[str], optional: set[str] = frozenset()
) -> None:
    unknown = set(obj) - required - optional
    if unknown:
        _fail(path, f"unexpected key {sorted(unknown)[0]!r}")
    missing = required - set(obj)
    if missing:
        _fail(path, f"missing key {sorted(missing)[0]!r}")


def _range_problem(
    minimum: float | None,
    maximum: float | None,
    exclusive_minimum: bool,
) -> str:
    if minimum is not None and maximum is not None:
        return f"expected a finite number in [{minimum:g}, {maximum:g}]"
    if minimum is not None:
        comparison = "greater than" if exclusive_minimum else "at least"
        return f"expected a finite number {comparison} {minimum:g}"
    if maximum is not None:
        return f"expected a finite number at most {maximum:g}"
    return "expected a finite number"


def _number(
    value: object,
    path: str,
    *,
    minimum: float | None = None,
    maximum: float | None = None,
    exclusive_minimum: bool = False,
) -> float:
    problem = _range_problem(minimum, maximum, exclusive_minimum)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _fail(path, problem)
    number = float(value)
    below = minimum is not None and (
        number <= minimum if exclusive_minimum else number < minimum
    )
    above = maximum is not None and number > maximum
    if not math.isfinite(number) or below or above:
        _fail(path, problem)
    return number


def _integer(value: object, path: str, *, minimum: int, maximum: int) -> int:
    problem = f"expected an integer in [{minimum}, {maximum}]"
    if isinstance(value, bool) or not isinstance(value, int):
        _fail(path, problem)
    if not minimum <= value <= maximum:
        _fail(path, problem)
    return value


def _node(value: object, path: str, seen_ids: set[str]) -> Node:
    obj = _object(value, path)
    _require_keys(
        obj,
        path,
        {"id", "lat", "lon", "tx_power_dbm", "antenna_gain_dbi"},
        {"rx_sensitivity_dbm", "elevation_m", "antenna_height_m"},
    )

    node_id = obj["id"]
    if not isinstance(node_id, str) or not node_id:
        _fail(f"{path}.id", "expected a non-empty string")
    if node_id in seen_ids:
        _fail(f"{path}.id", f"duplicate node id {node_id!r}")
    seen_ids.add(node_id)

    elevation = obj.get("elevation_m")
    return Node(
        id=node_id,
        lat=_number(obj["lat"], f"{path}.lat", minimum=-90.0, maximum=90.0),
        lon=_number(obj["lon"], f"{path}.lon", minimum=-180.0, maximum=180.0),
        tx_power_dbm=_number(obj["tx_power_dbm"], f"{path}.tx_power_dbm"),
        antenna_gain_dbi=_number(
            obj["antenna_gain_dbi"], f"{path}.antenna_gain_dbi"
        ),
        rx_sensitivity_dbm=_number(
            obj.get("rx_sensitivity_dbm", -137.0), f"{path}.rx_sensitivity_dbm"
        ),
        elevation_m=(
            None
            if elevation is None
            else _number(
                elevation, f"{path}.elevation_m", minimum=-500.0, maximum=9000.0
            )
        ),
        antenna_height_m=_number(
            obj.get("antenna_height_m", 0.0),
            f"{path}.antenna_height_m",
            minimum=0.0,
            maximum=500.0,
        ),
    )


def parse_scenario(raw: object) -> Scenario:
    """Validate an already-parsed scenario mapping."""
    root = _object(raw, "scenario")
    _require_keys(root, "scenario", {"radio", "hop_limit", "nodes"})

    radio_obj = _object(root["radio"], "radio")
    _require_keys(radio_obj, "radio", {"frequency_mhz"})
    frequency_mhz = _number(
        radio_obj["frequency_mhz"],
        "radio.frequency_mhz",
        minimum=0.0,
        exclusive_minimum=True,
    )

    hop_limit = _integer(root["hop_limit"], "hop_limit", minimum=0, maximum=7)

    nodes_value = root["nodes"]
    if not isinstance(nodes_value, list) or not nodes_value:
        _fail("nodes", "expected a non-empty list")

    seen_ids: set[str] = set()
    nodes = tuple(
        _node(value, f"nodes[{index}]", seen_ids)
        for index, value in enumerate(nodes_value)
    )

    return Scenario(
        radio=RadioProfile(frequency_mhz=frequency_mhz),
        hop_limit=hop_limit,
        nodes=nodes,
    )


def load_scenario(path: str | Path) -> Scenario:
    """Load and validate a UTF-8 JSON scenario.

    Every failure (unreadable file, invalid JSON, schema violation) is raised
    as :class:`ScenarioError`; unknown keys are rejected.
    """
    source = Path(path)
    try:
        text = source.read_text(encoding="utf-8")
    except OSError as exc:
        raise ScenarioError(f"{source}: cannot read scenario: {exc}") from exc
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ScenarioError(f"{source}: invalid JSON: {exc}") from exc
    return parse_scenario(raw)
