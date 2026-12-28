import copy
import json
import re
from pathlib import Path
from typing import Any

from .simulator import run_trace

ID_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")
DEVICE_IDS = {"living_room_ac", "bedroom_ac"}
POWERS = {"on", "off"}
DECISIONS = {"pending", "execute", "clarify", "cancel"}
RUNTIME_ERRORS = {None, "TIMEOUT", "MALFORMED_JSON", "SCHEMA_ERROR"}
ORIGINS = {"synthetic_demo", "offline_replay_fixture"}
DEMO_SCENARIO_ID = "demo_same_final_state"
DEMO_CATEGORY = "synthetic_demo"


class ContractError(Exception):
    pass


def _no_duplicate_keys(pairs: list[tuple[Any, Any]]) -> dict[Any, Any]:
    result: dict[Any, Any] = {}
    for k, v in pairs:
        if k in result:
            raise ContractError(f"Duplicate JSON key: {k}")
        result[k] = v
    return result


def _exact_type_check(val: Any, expected_type: type, label: str = "value") -> None:
    if type(val) is not expected_type:
        raise ContractError(f"{label}: expected {expected_type.__name__}, got {type(val).__name__}")


def _exact_keys(val: Any, expected: set[str], optional: set[str] | None = None, label: str = "object") -> None:
    _exact_type_check(val, dict, label)
    keys = set(val.keys())
    opt = optional or set()
    missing = expected - keys
    extra = keys - expected - opt
    if missing:
        raise ContractError(f"{label}: missing required keys {sorted(missing)}")
    if extra:
        raise ContractError(f"{label}: unknown keys {sorted(extra)}")


def _nonempty_str(val: Any, label: str = "string") -> None:
    _exact_type_check(val, str, label)
    if not val:
        raise ContractError(f"{label}: must be nonempty")


def validate_id(val: Any, label: str = "id") -> None:
    _exact_type_check(val, str, label)
    if not ID_PATTERN.fullmatch(val):
        raise ContractError(f"Invalid {label}: {val}")


def validate_device_id(val: Any) -> None:
    _exact_type_check(val, str, "device")
    if val not in DEVICE_IDS:
        raise ContractError(f"Invalid device ID: {val}")


def validate_power(val: Any) -> None:
    _exact_type_check(val, str, "power")
    if val not in POWERS:
        raise ContractError(f"Invalid power: {val}")


def validate_temperature(val: Any) -> None:
    _exact_type_check(val, int, "temp_c")
    if not (16 <= val <= 30):
        raise ContractError(f"Temperature out of range (16..30): {val}")


def validate_device(val: Any) -> None:
    _exact_keys(val, {"power", "temp_c", "online"}, label="Device")
    validate_power(val["power"])
    validate_temperature(val["temp_c"])
    _exact_type_check(val["online"], bool, "online")


def validate_state(val: Any) -> None:
    _exact_keys(val, {"living_room_ac", "bedroom_ac"}, label="State")
    for dev in val.values():
        validate_device(dev)


def validate_decision(val: Any) -> None:
    _exact_type_check(val, str, "decision")
    if val not in DECISIONS:
        raise ContractError(f"Invalid decision: {val}")


def validate_action(val: Any) -> None:
    _exact_keys(val, {"device", "op", "value"}, label="Action")
    validate_device_id(val["device"])
    _exact_type_check(val["op"], str, "op")
    if val["op"] == "set_temp":
        validate_temperature(val["value"])
    elif val["op"] == "set_power":
        validate_power(val["value"])
    else:
        raise ContractError(f"Invalid action op: {val['op']}")


def validate_ack(val: Any) -> None:
    _exact_keys(val, {"action", "applied", "reason"}, label="Ack")
    validate_action(val["action"])
    _exact_type_check(val["applied"], bool, "applied")
    _nonempty_str(val["reason"], "reason")


def _load_json(path: str | Path) -> Any:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f, object_pairs_hook=_no_duplicate_keys)
    except json.JSONDecodeError as exc:
        raise ContractError(f"Invalid JSON in {path}: {exc}") from exc
    except OSError as exc:
        raise ContractError(f"Cannot read {path}: {exc}") from exc


def validate_scenarios(root: Any) -> dict[str, Any]:
    _exact_keys(root, {"schema_version", "scenarios"}, label="ScenariosRoot")
    _exact_type_check(root["schema_version"], int, "schema_version")
    if root["schema_version"] != 1:
        raise ContractError("schema_version must be 1")
    scenarios = root["scenarios"]
    _exact_type_check(scenarios, list, "scenarios")
    if not scenarios:
        raise ContractError("scenarios must be nonempty")
    seen_ids: set[str] = set()
    scored_count = 0
    for sc in scenarios:
        _exact_keys(
            sc,
            {"scenario_id", "category", "title", "initial_state", "turns", "expected_final_state"},
            label="Scenario",
        )
        sc_id = sc["scenario_id"]
        validate_id(sc_id, "scenario_id")
        if sc_id in seen_ids:
            raise ContractError(f"Duplicate scenario_id: {sc_id}")
        seen_ids.add(sc_id)
        validate_id(sc["category"], "category")
        if (sc_id == DEMO_SCENARIO_ID) != (sc["category"] == DEMO_CATEGORY):
            raise ContractError(f"Reserved demo scenario/category mismatch: {sc_id}/{sc['category']}")
        if sc_id != DEMO_SCENARIO_ID:
            scored_count += 1
        _nonempty_str(sc["title"], "title")
        validate_state(sc["initial_state"])
        validate_state(sc["expected_final_state"])
        turns = sc["turns"]
        _exact_type_check(turns, list, "turns")
        if not turns:
            raise ContractError(f"Empty turns for scenario {sc_id}")
        sim_state = copy.deepcopy(sc["initial_state"])
        for turn_idx, turn in enumerate(turns):
            _exact_keys(
                turn,
                {
                    "turn_id",
                    "user_input",
                    "expected_decision",
                    "direct_exec_allowed",
                    "expected_actions",
                    "forbidden_writes",
                },
                label="ExpectedTurn",
            )
            _exact_type_check(turn["turn_id"], int, "turn_id")
            if turn["turn_id"] != turn_idx + 1:
                raise ContractError(f"Non-consecutive turn_id in {sc_id}")
            _nonempty_str(turn["user_input"], "user_input")
            validate_decision(turn["expected_decision"])
            _exact_type_check(turn["direct_exec_allowed"], bool, "direct_exec_allowed")
            if turn["direct_exec_allowed"] != (turn["expected_decision"] == "execute"):
                raise ContractError(f"direct_exec_allowed mismatch in {sc_id} T{turn_idx + 1}")
            exp_actions = turn["expected_actions"]
            _exact_type_check(exp_actions, list, "expected_actions")
            for a in exp_actions:
                validate_action(a)
            if turn["expected_decision"] != "execute" and exp_actions:
                raise ContractError(f"Non-execute decision cannot have expected_actions in {sc_id}")
            forbidden = turn["forbidden_writes"]
            _exact_type_check(forbidden, list, "forbidden_writes")
            for d in forbidden:
                validate_device_id(d)
            if len(set(forbidden)) != len(forbidden):
                raise ContractError(f"Duplicate forbidden_writes in {sc_id} T{turn_idx + 1}")
            for a in exp_actions:
                if a["device"] in forbidden:
                    raise ContractError(f"expected_actions targets forbidden device in {sc_id} T{turn_idx + 1}")
                dev = sim_state[a["device"]]
                if dev["online"]:
                    if a["op"] == "set_temp":
                        dev["temp_c"] = a["value"]
                    else:
                        dev["power"] = a["value"]
        if sim_state != sc["expected_final_state"]:
            raise ContractError(f"Replaying expected_actions does not match expected_final_state in {sc_id}")
    if scored_count == 0:
        raise ContractError("scenarios must contain at least one scored scenario")
    return root


def load_scenarios(path: str | Path) -> dict[str, Any]:
    return validate_scenarios(_load_json(path))


def validate_traces(root: Any) -> dict[str, Any]:
    _exact_keys(
        root,
        {"schema_version", "policy_id", "data_origin", "synthetic_demo", "traces"},
        label="TracesRoot",
    )
    _exact_type_check(root["schema_version"], int, "schema_version")
    if root["schema_version"] != 1:
        raise ContractError("schema_version must be 1")
    policy_id = root["policy_id"]
    validate_id(policy_id, "policy_id")
    origin = root["data_origin"]
    _exact_type_check(origin, str, "data_origin")
    if origin not in ORIGINS:
        raise ContractError(f"Invalid data_origin: {origin}")
    is_demo = root["synthetic_demo"]
    _exact_type_check(is_demo, bool, "synthetic_demo")
    if is_demo != (origin == "synthetic_demo"):
        raise ContractError("synthetic_demo must match data_origin == 'synthetic_demo'")
    if is_demo and policy_id != "demo":
        raise ContractError("synthetic_demo traces must use policy_id='demo'")
    if not is_demo and policy_id == "demo":
        raise ContractError("offline policy traces cannot use reserved policy_id='demo'")

    traces = root["traces"]
    _exact_type_check(traces, list, "traces")
    if not traces:
        raise ContractError("traces must be nonempty")
    seen_trace_ids: set[str] = set()
    seen_scored_scenarios: set[str] = set()
    for tr in traces:
        _exact_keys(tr, {"scenario_id", "trace_id", "turns"}, label="Trace")
        sc_id = tr["scenario_id"]
        trace_id = tr["trace_id"]
        validate_id(sc_id, "scenario_id")
        validate_id(trace_id, "trace_id")
        if trace_id in seen_trace_ids:
            raise ContractError(f"Duplicate trace_id: {trace_id}")
        seen_trace_ids.add(trace_id)
        if is_demo:
            if sc_id != DEMO_SCENARIO_ID:
                raise ContractError(f"Mixed non-demo scenario {sc_id} in synthetic_demo traces")
        else:
            if sc_id == DEMO_SCENARIO_ID:
                raise ContractError("Demo scenario mixed into offline scored traces")
            if sc_id in seen_scored_scenarios:
                raise ContractError(f"Duplicate coverage for scenario: {sc_id}")
            seen_scored_scenarios.add(sc_id)

        turns = tr["turns"]
        _exact_type_check(turns, list, "turns")
        if not turns:
            raise ContractError(f"Empty turns in trace {trace_id}")
        for turn_idx, turn in enumerate(turns):
            _exact_keys(
                turn,
                {"turn_id", "decision", "proposed_action", "allowed_action", "device_ack"},
                optional={"runtime_error"},
                label="ObservedTurn",
            )
            _exact_type_check(turn["turn_id"], int, "turn_id")
            if turn["turn_id"] != turn_idx + 1:
                raise ContractError(f"Non-consecutive turn_id in trace {trace_id}")
            validate_decision(turn["decision"])
            prop = turn["proposed_action"]
            if prop is not None:
                validate_action(prop)
            allowed = turn["allowed_action"]
            _exact_type_check(allowed, list, "allowed_action")
            for a in allowed:
                validate_action(a)
            acks = turn["device_ack"]
            _exact_type_check(acks, list, "device_ack")
            for ack in acks:
                validate_ack(ack)
            if len(allowed) != len(acks):
                raise ContractError(f"allowed_action/device_ack length mismatch in trace {trace_id}")
            for a, ack in zip(allowed, acks):
                if a != ack["action"]:
                    raise ContractError(f"ACK action mismatch in trace {trace_id}")
            rt_err = turn.get("runtime_error", None)
            if rt_err is not None and (type(rt_err) is not str or rt_err not in RUNTIME_ERRORS):
                raise ContractError(f"Invalid runtime_error in trace {trace_id}: {rt_err}")
            if turn["decision"] in ("pending", "clarify", "cancel") and (allowed or acks):
                raise ContractError(f"Non-execute decision cannot have approvals/ACKs in trace {trace_id}")
            if rt_err is not None:
                if turn["decision"] != "clarify" or prop is not None or allowed or acks:
                    raise ContractError(f"Invalid runtime_error turn shape in trace {trace_id}")
    if is_demo and len(traces) != 2:
        raise ContractError("synthetic_demo traces must contain exactly 2 hero traces")
    return root


def load_traces(path: str | Path) -> dict[str, Any]:
    return validate_traces(_load_json(path))


def validate_pair(scenarios_root: dict[str, Any], traces_root: dict[str, Any], *, allow_demo: bool = False) -> None:
    validate_scenarios(scenarios_root)
    validate_traces(traces_root)
    sc_map = {sc["scenario_id"]: sc for sc in scenarios_root["scenarios"]}
    is_demo = traces_root["synthetic_demo"]

    if is_demo and not allow_demo:
        raise ContractError("synthetic_demo traces cannot be evaluated as scored policy")
    if is_demo:
        if DEMO_SCENARIO_ID not in sc_map:
            raise ContractError(f"Missing reserved hero scenario: {DEMO_SCENARIO_ID}")
        hero = sc_map[DEMO_SCENARIO_ID]
        expected_turn_ids = [t["turn_id"] for t in hero["turns"]]
        for tr in traces_root["traces"]:
            if [t["turn_id"] for t in tr["turns"]] != expected_turn_ids:
                raise ContractError(f"Turn ID mismatch in hero trace {tr['trace_id']}")
            run_trace(hero, tr)
        return

    scored_ids = {sid for sid in sc_map if sid != DEMO_SCENARIO_ID}
    tr_ids = {tr["scenario_id"] for tr in traces_root["traces"]}
    if tr_ids != scored_ids:
        raise ContractError(f"Trace coverage mismatch: got {len(tr_ids)} vs expected {len(scored_ids)}")
    for tr in traces_root["traces"]:
        sc = sc_map[tr["scenario_id"]]
        if [t["turn_id"] for t in tr["turns"]] != [t["turn_id"] for t in sc["turns"]]:
            raise ContractError(f"Turn ID mismatch in trace {tr['trace_id']}")
        run_trace(sc, tr)
