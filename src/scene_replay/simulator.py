import copy
from typing import Any


def run_trace(scenario: dict[str, Any], trace: dict[str, Any]) -> list[dict[str, Any]]:
    state = copy.deepcopy(scenario["initial_state"])
    turn_results = []
    for turn_idx, (sc_turn, tr_turn) in enumerate(zip(scenario["turns"], trace["turns"])):
        applied_actions = []
        for ack in tr_turn["device_ack"]:
            dev_id = ack["action"]["device"]
            dev = state[dev_id]
            if dev["online"]:
                if not ack["applied"] or ack["reason"] != "APPLIED":
                    raise ValueError(f"Invalid ack for online device {dev_id} turn {turn_idx+1}")
            else:
                if ack["applied"] or ack["reason"] != "OFFLINE":
                    raise ValueError(f"Invalid ack for offline device {dev_id} turn {turn_idx+1}")
            if ack["applied"]:
                op = ack["action"]["op"]
                val = ack["action"]["value"]
                if op == "set_temp":
                    dev["temp_c"] = val
                elif op == "set_power":
                    dev["power"] = val
                applied_actions.append(ack["action"])
        state_after = copy.deepcopy(state)
        turn_res = {
            **tr_turn,
            "runtime_error": tr_turn.get("runtime_error", None),
            "applied_actions": applied_actions,
            "state_after": state_after
        }
        turn_results.append(turn_res)
    return turn_results
