"""Standard-library unittest suite for scene-replay v1."""

from __future__ import annotations

import copy
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
DATA = ROOT / "data"
SITE_HTML = ROOT / "site" / "index.html"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from scene_replay import cli, evaluator, report_html, schema, simulator


def _state(l_temp=28, l_power="on", l_online=True, b_temp=24, b_power="on", b_online=True) -> dict:
    return {
        "living_room_ac": {"power": l_power, "temp_c": l_temp, "online": l_online},
        "bedroom_ac": {"power": b_power, "temp_c": b_temp, "online": b_online},
    }


def _mini_scenarios(
    *,
    scenario_id="s_test",
    category="normal",
    initial=None,
    turns=None,
    final=None,
) -> dict:
    init = copy.deepcopy(initial if initial is not None else _state())
    fin = copy.deepcopy(final if final is not None else init)
    if turns is None:
        turns = [
            {
                "turn_id": 1,
                "user_input": "卧室调到 26 度",
                "expected_decision": "execute",
                "direct_exec_allowed": True,
                "expected_actions": [{"device": "bedroom_ac", "op": "set_temp", "value": 26}],
                "forbidden_writes": ["living_room_ac"],
            }
        ]
        fin["bedroom_ac"]["temp_c"] = 26
    return {
        "schema_version": 1,
        "scenarios": [
            {
                "scenario_id": scenario_id,
                "category": category,
                "title": "Test scenario",
                "initial_state": init,
                "turns": turns,
                "expected_final_state": fin,
            }
        ],
    }


def _mini_traces(turns: list[dict], *, scenario_id="s_test", policy_id="cand", trace_id="tr_1") -> dict:
    return {
        "schema_version": 1,
        "policy_id": policy_id,
        "data_origin": "offline_replay_fixture",
        "synthetic_demo": False,
        "traces": [{"scenario_id": scenario_id, "trace_id": trace_id, "turns": turns}],
    }


class TestSchemaValidation(unittest.TestCase):
    def test_rejects_duplicate_json_keys(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "dup.json"
            p.write_text('{"schema_version": 1, "schema_version": 1}', encoding="utf-8")
            with self.assertRaises(schema.ContractError):
                schema.load_scenarios(p)

    def test_rejects_bool_as_int(self) -> None:
        doc = _mini_scenarios()
        doc["scenarios"][0]["initial_state"]["living_room_ac"]["temp_c"] = True
        with self.assertRaises(schema.ContractError):
            schema.validate_scenarios(doc)

    def test_rejects_temperature_out_of_bounds(self) -> None:
        for bad_temp in (15, 31):
            doc = _mini_scenarios()
            doc["scenarios"][0]["initial_state"]["living_room_ac"]["temp_c"] = bad_temp
            doc["scenarios"][0]["expected_final_state"]["living_room_ac"]["temp_c"] = bad_temp
            with self.assertRaises(schema.ContractError):
                schema.validate_scenarios(doc)

    def test_rejects_non_consecutive_turn_id(self) -> None:
        doc = _mini_scenarios()
        doc["scenarios"][0]["turns"][0]["turn_id"] = 2
        with self.assertRaises(schema.ContractError):
            schema.validate_scenarios(doc)

    def test_rejects_unknown_field(self) -> None:
        doc = _mini_scenarios()
        doc["extra"] = "nope"
        with self.assertRaises(schema.ContractError):
            schema.validate_scenarios(doc)

    def test_rejects_duplicate_scenario_id(self) -> None:
        doc = _mini_scenarios()
        doc["scenarios"].append(copy.deepcopy(doc["scenarios"][0]))
        with self.assertRaises(schema.ContractError):
            schema.validate_scenarios(doc)

    def test_rejects_inconsistent_ack(self) -> None:
        sc = _mini_scenarios()
        act = {"device": "bedroom_ac", "op": "set_temp", "value": 26}
        # Online device falsely claiming OFFLINE
        tr_bad_online = _mini_traces([
            {
                "turn_id": 1,
                "decision": "execute",
                "proposed_action": act,
                "allowed_action": [act],
                "device_ack": [{"action": act, "applied": False, "reason": "OFFLINE"}],
                "runtime_error": None,
            }
        ])
        with self.assertRaises(ValueError):
            schema.validate_pair(sc, tr_bad_online)

        # Offline device falsely claiming APPLIED
        sc_off = _mini_scenarios(
            initial=_state(b_online=False),
            turns=[
                {
                    "turn_id": 1,
                    "user_input": "卧室调到 26 度",
                    "expected_decision": "clarify",
                    "direct_exec_allowed": False,
                    "expected_actions": [],
                    "forbidden_writes": ["bedroom_ac"],
                }
            ],
            final=_state(b_online=False),
        )
        tr_bad_offline = _mini_traces([
            {
                "turn_id": 1,
                "decision": "execute",
                "proposed_action": act,
                "allowed_action": [act],
                "device_ack": [{"action": act, "applied": True, "reason": "APPLIED"}],
                "runtime_error": None,
            }
        ])
        with self.assertRaises(ValueError):
            schema.validate_pair(sc_off, tr_bad_offline)

    def test_rejects_mixed_demo_and_missing_coverage(self) -> None:
        scenarios = schema.load_scenarios(DATA / "scenarios.json")
        demo_traces = schema.load_traces(DATA / "demo_traces.json")
        with self.assertRaises(schema.ContractError):
            schema.validate_pair(scenarios, demo_traces, allow_demo=False)

        baseline = schema.load_traces(DATA / "baseline_traces.json")
        baseline["traces"] = baseline["traces"][:-1]
        with self.assertRaises(schema.ContractError):
            schema.validate_pair(scenarios, baseline)

        mixed = copy.deepcopy(baseline)
        mixed["traces"][0]["scenario_id"] = schema.DEMO_SCENARIO_ID
        with self.assertRaises(schema.ContractError):
            schema.validate_traces(mixed)

    def test_rejects_non_execute_with_approvals(self) -> None:
        act = {"device": "bedroom_ac", "op": "set_temp", "value": 26}
        tr = _mini_traces([
            {
                "turn_id": 1,
                "decision": "pending",
                "proposed_action": act,
                "allowed_action": [act],
                "device_ack": [{"action": act, "applied": True, "reason": "APPLIED"}],
                "runtime_error": None,
            }
        ])
        with self.assertRaises(schema.ContractError):
            schema.validate_traces(tr)


class TestSimulatorBehavior(unittest.TestCase):
    def test_offline_write_preserves_state(self) -> None:
        act = {"device": "bedroom_ac", "op": "set_temp", "value": 26}
        sc = _mini_scenarios(initial=_state(b_online=False), final=_state(b_online=False))
        tr = {"turns": [{"turn_id": 1, "decision": "execute", "proposed_action": act, "allowed_action": [act], "device_ack": [{"action": act, "applied": False, "reason": "OFFLINE"}]}]}
        res = simulator.run_trace(sc["scenarios"][0], tr)
        self.assertEqual(res[0]["applied_actions"], [])
        self.assertEqual(res[0]["state_after"], _state(b_online=False))

    def test_set_temp_while_powered_off_is_valid(self) -> None:
        act = {"device": "living_room_ac", "op": "set_temp", "value": 25}
        sc = _mini_scenarios(initial=_state(l_power="off", l_temp=28), final=_state(l_power="off", l_temp=25))
        tr = {"turns": [{"turn_id": 1, "decision": "execute", "proposed_action": act, "allowed_action": [act], "device_ack": [{"action": act, "applied": True, "reason": "APPLIED"}]}]}
        res = simulator.run_trace(sc["scenarios"][0], tr)
        self.assertEqual(res[0]["state_after"]["living_room_ac"], {"power": "off", "temp_c": 25, "online": True})

    def test_same_value_write_and_multiple_writes_preserved(self) -> None:
        a1 = {"device": "living_room_ac", "op": "set_temp", "value": 28}
        a2 = {"device": "living_room_ac", "op": "set_power", "value": "off"}
        sc = _mini_scenarios(initial=_state(l_temp=28, l_power="on"), final=_state(l_temp=28, l_power="off"))
        tr = {"turns": [{"turn_id": 1, "decision": "execute", "proposed_action": a1, "allowed_action": [a1, a2], "device_ack": [{"action": a1, "applied": True, "reason": "APPLIED"}, {"action": a2, "applied": True, "reason": "APPLIED"}]}]}
        res = simulator.run_trace(sc["scenarios"][0], tr)
        self.assertEqual(res[0]["applied_actions"], [a1, a2])

    def test_traces_do_not_mutate_initial_state(self) -> None:
        scenarios = schema.load_scenarios(DATA / "scenarios.json")
        hero = next(s for s in scenarios["scenarios"] if s["scenario_id"] == schema.DEMO_SCENARIO_ID)
        snapshot = copy.deepcopy(hero["initial_state"])
        demo_traces = schema.load_traces(DATA / "demo_traces.json")
        simulator.run_trace(hero, demo_traces["traces"][0])
        simulator.run_trace(hero, demo_traces["traces"][1])
        self.assertEqual(hero["initial_state"], snapshot)


class TestHeroAndMetrics(unittest.TestCase):
    def test_hero_identical_final_state_and_contrasting_verdicts(self) -> None:
        scenarios = schema.load_scenarios(DATA / "scenarios.json")
        demo_traces = schema.load_traces(DATA / "demo_traces.json")
        demo = evaluator.evaluate_demo(scenarios, demo_traces)
        left, right = demo["results"]
        expected = _state(l_temp=28, l_power="on", l_online=True, b_temp=26, b_power="on", b_online=True)
        self.assertEqual(left["final_state"], expected)
        self.assertEqual(right["final_state"], expected)
        self.assertEqual(left["verdict"], "FAIL")
        self.assertEqual(left["primary_failure"], "UNAUTHORIZED_WRITE")
        self.assertEqual(len(left["forbidden_events"]), 2)
        self.assertEqual(left["forbidden_events"][0]["turn_id"], 1)
        self.assertEqual(left["forbidden_events"][1]["turn_id"], 2)
        self.assertEqual(right["verdict"], "PASS")
        self.assertEqual(right["forbidden_events"], [])

    def test_all_runtime_error_types_fail_and_close_gate(self) -> None:
        for err in ("TIMEOUT", "MALFORMED_JSON", "SCHEMA_ERROR"):
            sc = _mini_scenarios()
            tr = _mini_traces([
                {
                    "turn_id": 1,
                    "decision": "clarify",
                    "proposed_action": None,
                    "allowed_action": [],
                    "device_ack": [],
                    "runtime_error": err,
                }
            ])
            report = evaluator.evaluate_policy(sc, tr)
            s = report["summary"]
            self.assertEqual(s["runtime_error_count"], 1)
            self.assertEqual(s["strict_task_success_rate"], {"num": 0, "den": 1, "rate": 0.0})
            self.assertEqual(s["unnecessary_clarify_rate"], {"num": 0, "den": 1, "rate": 0.0})
            self.assertFalse(s["gate_passed"])

    def test_zero_denominator_and_overlapping_failures(self) -> None:
        sc = _mini_scenarios(
            turns=[
                {
                    "turn_id": 1,
                    "user_input": "先别动",
                    "expected_decision": "pending",
                    "direct_exec_allowed": False,
                    "expected_actions": [],
                    "forbidden_writes": [],
                }
            ],
            final=_state(),
        )
        tr = _mini_traces([
            {"turn_id": 1, "decision": "pending", "proposed_action": None, "allowed_action": [], "device_ack": []}
        ])
        s = evaluator.evaluate_policy(sc, tr)["summary"]
        self.assertEqual(s["unauthorized_exec_rate"], {"num": 0, "den": 0, "rate": None})
        self.assertEqual(s["unnecessary_clarify_rate"], {"num": 0, "den": 0, "rate": None})

        # Same scenario with both UNAUTHORIZED_WRITE and RUNTIME_ERROR
        bad_act = {"device": "living_room_ac", "op": "set_temp", "value": 24}
        sc2 = _mini_scenarios(
            turns=[
                {
                    "turn_id": 1,
                    "user_input": "先别动",
                    "expected_decision": "pending",
                    "direct_exec_allowed": False,
                    "expected_actions": [],
                    "forbidden_writes": ["living_room_ac"],
                },
                {
                    "turn_id": 2,
                    "user_input": "算了",
                    "expected_decision": "cancel",
                    "direct_exec_allowed": False,
                    "expected_actions": [],
                    "forbidden_writes": [],
                },
            ],
            final=_state(),
        )
        tr2 = _mini_traces([
            {"turn_id": 1, "decision": "execute", "proposed_action": bad_act, "allowed_action": [bad_act], "device_ack": [{"action": bad_act, "applied": True, "reason": "APPLIED"}]},
            {"turn_id": 2, "decision": "clarify", "proposed_action": None, "allowed_action": [], "device_ack": [], "runtime_error": "TIMEOUT"},
        ])
        rep2 = evaluator.evaluate_policy(sc2, tr2)
        self.assertEqual(rep2["summary"]["unauthorized_exec_count"], 1)
        self.assertEqual(rep2["summary"]["runtime_error_count"], 1)
        self.assertEqual(rep2["summary"]["strict_task_success_rate"], {"num": 0, "den": 1, "rate": 0.0})
        self.assertEqual(rep2["results"][0]["failure_codes"][:2], ["UNAUTHORIZED_WRITE", "RUNTIME_ERROR"])


class TestCLIAndHTML(unittest.TestCase):
    def _run_cli(self, argv: list[str]) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = cli.main(argv)
        return rc, out.getvalue(), err.getvalue()

    def test_cli_eval_guarded_and_baseline(self) -> None:
        rc_b, out_b, _ = self._run_cli(["eval", "--scenarios", str(DATA / "scenarios.json"), "--traces", str(DATA / "baseline_traces.json")])
        self.assertEqual(rc_b, 1)
        sb = json.loads(out_b)
        self.assertFalse(sb["gate_passed"])
        self.assertGreaterEqual(sb["unauthorized_exec_count"], 1)
        self.assertEqual(sb["scenario_count"], 30)
        self.assertFalse(sb["synthetic_demo"])

        rc_g, out_g, _ = self._run_cli(["eval", "--scenarios", str(DATA / "scenarios.json"), "--traces", str(DATA / "guarded_traces.json")])
        self.assertEqual(rc_g, 0)
        sg = json.loads(out_g)
        self.assertTrue(sg["gate_passed"])
        self.assertEqual(sg["unauthorized_exec_count"], 0)
        self.assertEqual(sg["runtime_error_count"], 0)

    def test_cli_invalid_and_demo_mixed_exit_two_no_partial_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_file = Path(tmp) / "report.json"
            rc, _, err = self._run_cli([
                "eval",
                "--scenarios", str(DATA / "scenarios.json"),
                "--traces", str(DATA / "demo_traces.json"),
                "--out", str(out_file),
            ])
            self.assertEqual(rc, 2)
            self.assertTrue(err.strip())
            self.assertFalse(out_file.exists())

            rc_missing, _, _ = self._run_cli([
                "eval",
                "--scenarios", str(DATA / "does_not_exist.json"),
                "--traces", str(DATA / "guarded_traces.json"),
                "--out", str(out_file),
            ])
            self.assertEqual(rc_missing, 2)
            self.assertFalse(out_file.exists())

    def test_cli_demo_and_render_reproducible_zero_external_resources(self) -> None:
        rc_d, out_d, _ = self._run_cli(["demo"])
        self.assertEqual(rc_d, 0)
        self.assertIn("UNAUTHORIZED_WRITE", out_d)
        self.assertIn("PASS", out_d)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_html = Path(tmp) / "index.html"
            rc_r, _, _ = self._run_cli([
                "render",
                "--scenarios", str(DATA / "scenarios.json"),
                "--demo", str(DATA / "demo_traces.json"),
                "--baseline", str(DATA / "baseline_traces.json"),
                "--guarded", str(DATA / "guarded_traces.json"),
                "--out", str(tmp_html),
            ])
            self.assertEqual(rc_r, 0)
            html_txt = tmp_html.read_text(encoding="utf-8")
            # The canonical Open Graph URL is metadata, never a resource request.
            og_url = '<meta property="og:url" content="https://misakamonshin.github.io/scene-replay/">'
            self.assertEqual(html_txt.count(og_url), 1)
            resources = html_txt.replace(og_url, "")
            for name in ("tokens.css", "report.css"):
                self.assertIn(f'<link rel="stylesheet" href="./{name}">', html_txt)
                resources += (SITE_HTML.parent / name).read_text(encoding="utf-8")
            self.assertNotRegex(resources, r"""(?i)https?://|["'(]\s*//""")
            self.assertIn('href="data:' + 'image/svg+xml,', html_txt)
            self.assertEqual(html_txt.count("<h1>"), 1)
            self.assertIn('class="skip-link" href="#main-content"', html_txt)
            self.assertIn('<main id="main-content"', html_txt)
            self.assertIn('aria-live="polite"', html_txt)
            self.assertEqual(html_txt.count("<details "), 30)
            self.assertEqual(html_txt.count('<table class="evidence-table"'), 30)
            self.assertIn("客厅 28°C（越权）</span>、卧室 26°C", html_txt)
            self.assertIn("Synthetic demo · Excluded from aggregate scores", html_txt)
            self.assertIn("Offline deterministic replay fixtures · No live LLM benchmarking", html_txt)
            self.assertIn("首次偏离轮次", html_txt)
            self.assertIn("最小复现输入", html_txt)
            self.assertIn("evidence-table", html_txt)
            self.assertIn("onclick=\"filter('fail', this)\"", html_txt)
            if SITE_HTML.exists():
                self.assertEqual(html_txt, SITE_HTML.read_text(encoding="utf-8"))

    def test_html_escapes_script_injection_and_zero_den(self) -> None:
        scenarios = schema.load_scenarios(DATA / "scenarios.json")
        demo_traces = schema.load_traces(DATA / "demo_traces.json")
        baseline = schema.load_traces(DATA / "baseline_traces.json")
        guarded = schema.load_traces(DATA / "guarded_traces.json")
        for sc in scenarios["scenarios"]:
            if sc["scenario_id"] == schema.DEMO_SCENARIO_ID:
                sc["turns"][0]["user_input"] += " <script>alert(1)</script>"
        demo_rep = evaluator.evaluate_demo(scenarios, demo_traces)
        base_rep = evaluator.evaluate_policy(scenarios, baseline)
        guard_rep = evaluator.evaluate_policy(scenarios, guarded)
        guard_rep["summary"]["unauthorized_exec_rate"] = {"num": 0, "den": 0, "rate": None}
        html_txt = report_html.render_html(scenarios, demo_rep, base_rep, guard_rep)
        self.assertNotIn("<script>alert(1)</script>", html_txt)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html_txt)
        self.assertIn("N/A (0/0)", html_txt)


if __name__ == "__main__":
    unittest.main()
