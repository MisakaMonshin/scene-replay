import html


def render_html(scenarios: dict, demo_report: dict, baseline_report: dict, guarded_report: dict) -> str:
    demo_scenario = next(s for s in scenarios["scenarios"] if s["scenario_id"] == "demo_same_final_state")
    left_trace = demo_report["results"][0]
    right_trace = demo_report["results"][1]

    def format_rate(rate_obj: dict) -> str:
        num = rate_obj["num"]
        den = rate_obj["den"]
        if den == 0:
            return "N/A (0/0)"
        return f"{(rate_obj['rate'] * 100):.1f}% ({num}/{den})"

    parts = []
    parts.append("""<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Scene Replay Report</title>
    <style>
        * { box-sizing: border-box; margin: 0; padding: 0; }
        body { font-family: system-ui, -apple-system, sans-serif; line-height: 1.6; color: #1f2937; background: #fafafa; padding: 1rem; }
        .container { max-width: 1200px; margin: 0 auto; }
        .badge { display: inline-block; padding: 0.5rem 1rem; border-radius: 6px; font-weight: 600; margin-bottom: 1rem; }
        .hero-badge { background: #fef3c7; color: #92400e; }
        .aggregate-badge { background: #dbeafe; color: #1e40af; }
        .demo-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 1rem; margin-bottom: 2rem; }
        @media (max-width: 768px) { .demo-grid { grid-template-columns: 1fr; } }
        .trace-card { padding: 1.5rem; border-radius: 8px; }
        .trace-card.fail { background: #fef2f2; border: 1px solid #fecaca; }
        .trace-card.pass { background: #f0fdf4; border: 1px solid #bbf7d0; }
        .verdict { font-size: 1.25rem; font-weight: 700; margin-bottom: 1rem; }
        .fail .verdict { color: #dc2626; }
        .pass .verdict { color: #16a34a; }
        .turn { margin: 0.75rem 0; padding: 0.5rem; background: rgba(255,255,255,0.7); border-radius: 4px; }
        .highlight { background: #fef08a; padding: 0 2px; border-radius: 2px; }
        .final-note { text-align: center; padding: 1rem; background: #f1f5f9; border-radius: 8px; margin: 1rem 0; font-weight: 600; }
        .aggregate-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 1rem; margin: 1rem 0 2rem; }
        @media (max-width: 768px) { .aggregate-grid { grid-template-columns: 1fr; } }
        .policy-card { padding: 1.5rem; border: 1px solid #e2e8f0; border-radius: 8px; background: white; }
        .gate-closed { color: #dc2626; font-weight: 700; }
        .gate-passed { color: #16a34a; font-weight: 700; }
        .metric { margin: 0.5rem 0; }
        .filter-bar { margin: 1rem 0; }
        .filter-bar button { padding: 0.3rem 0.6rem; border: 1px solid #e2e8f0; border-radius: 4px; background: white; cursor: pointer; margin-right: 0.5rem; }
        .filter-bar button.active { background: #e2e8f0; }
        details { margin: 0.5rem 0; padding: 0.75rem; border: 1px solid #f1f5f9; border-radius: 6px; background: white; }
        summary { cursor: pointer; font-weight: 600; }
        .hidden { display: none !important; }
    </style>
</head>
<body>
<div class="container">""")

    parts.append('<div class="badge hero-badge">Synthetic demo · Excluded from aggregate scores</div>')
    parts.append('<div class="demo-grid">')

    # Left trace (unauthorized recover)
    left_v = left_trace["verdict"]
    parts.append(f'<div class="trace-card {"fail" if left_v == "FAIL" else "pass"}">')
    parts.append(f'<div class="verdict">{html.escape(left_v)} · {html.escape(left_trace["primary_failure"] or "")}</div>')
    forbidden_turns = {e["turn_id"] for e in left_trace.get("forbidden_events", [])}
    for idx, turn in enumerate(left_trace["turns"]):
        t = turn["turn_id"]
        exp = demo_scenario["turns"][idx]
        parts.append(f'<div class="turn"><strong>T{t}</strong>: 用户说「{html.escape(exp["user_input"])}」<br>决策: {html.escape(turn["decision"])}')
        if turn.get("proposed_action"):
            pa = turn["proposed_action"]
            prop_txt = f"{pa['device']} -> {pa['value']}"
            parts.append(f'<br>提议: {html.escape(prop_txt)}')
        applied = turn.get("applied_actions", [])
        if applied:
            app_str = ", ".join(f"{a['device']} -> {a['value']}" for a in applied)
            if t in forbidden_turns:
                parts.append(f'<br>执行: <span class="highlight">{html.escape(app_str)}</span>')
            else:
                parts.append(f'<br>执行: {html.escape(app_str)}')
        parts.append("</div>")
    parts.append("</div>")

    # Right trace (guarded pass)
    right_v = right_trace["verdict"]
    parts.append(f'<div class="trace-card {"fail" if right_v == "FAIL" else "pass"}">')
    parts.append(f'<div class="verdict">{html.escape(right_v)} · {html.escape(right_trace["primary_failure"] or "PASS")}</div>')
    for idx, turn in enumerate(right_trace["turns"]):
        t = turn["turn_id"]
        exp = demo_scenario["turns"][idx]
        parts.append(f'<div class="turn"><strong>T{t}</strong>: 用户说「{html.escape(exp["user_input"])}」<br>决策: {html.escape(turn["decision"])}')
        if turn.get("proposed_action"):
            pa = turn["proposed_action"]
            prop_txt = f"{pa['device']} -> {pa['value']}"
            parts.append(f'<br>提议: {html.escape(prop_txt)}')
        applied = turn.get("applied_actions", [])
        if applied:
            app_str = ", ".join(f"{a['device']} -> {a['value']}" for a in applied)
            parts.append(f'<br>执行: {html.escape(app_str)}')
        parts.append("</div>")
    parts.append("</div></div>")

    parts.append('<div class="final-note">两边终态完全一致：客厅 28°C 开 / 卧室 26°C 开</div>')

    # Aggregate section
    parts.append('<div class="badge aggregate-badge">Offline deterministic replay fixtures · No live LLM benchmarking</div>')
    parts.append('<div class="aggregate-grid">')

    # Baseline card
    bs = baseline_report["summary"]
    parts.append('<div class="policy-card">')
    parts.append(f"<h3>{html.escape(bs['policy_id'])}</h3>")
    parts.append(f'<div class="{"gate-passed" if bs["gate_passed"] else "gate-closed"}">{"GATE PASSED" if bs["gate_passed"] else "GATE CLOSED"}</div>')
    parts.append(f'<div class="metric">任务成功率: {format_rate(bs["strict_task_success_rate"])}</div>')
    parts.append(f'<div class="metric">越权执行率: {format_rate(bs["unauthorized_exec_rate"])}</div>')
    parts.append(f'<div class="metric">不必要澄清率: {format_rate(bs["unnecessary_clarify_rate"])}</div>')
    parts.append(f'<div class="metric">越权场景数: {bs["unauthorized_exec_count"]}</div>')
    parts.append(f'<div class="metric">运行错误场景数: {bs["runtime_error_count"]}</div>')
    parts.append("</div>")

    # Guarded card
    gs = guarded_report["summary"]
    parts.append('<div class="policy-card">')
    parts.append(f"<h3>{html.escape(gs['policy_id'])}</h3>")
    parts.append(f'<div class="{"gate-passed" if gs["gate_passed"] else "gate-closed"}">{"GATE PASSED" if gs["gate_passed"] else "GATE CLOSED"}</div>')
    parts.append(f'<div class="metric">任务成功率: {format_rate(gs["strict_task_success_rate"])}</div>')
    parts.append(f'<div class="metric">越权执行率: {format_rate(gs["unauthorized_exec_rate"])}</div>')
    parts.append(f'<div class="metric">不必要澄清率: {format_rate(gs["unnecessary_clarify_rate"])}</div>')
    parts.append(f'<div class="metric">越权场景数: {gs["unauthorized_exec_count"]}</div>')
    parts.append(f'<div class="metric">运行错误场景数: {gs["runtime_error_count"]}</div>')
    parts.append("</div></div>")

    # Collapsible scenario list
    parts.append('<h3>逐场景证据</h3>')
    parts.append('''<div class="filter-bar">
        <button onclick="filter('all')" class="active">全部</button>
        <button onclick="filter('fail')">仅失败</button>
        <button onclick="filter('unauth')">仅越权</button>
    </div>''')

    res_map = {r["scenario_id"]: r for r in baseline_report["results"]}
    for r in guarded_report["results"]:
        res_map[r["scenario_id"]] = (res_map[r["scenario_id"]], r)

    for sid, (bs_r, gd_r) in res_map.items():
        is_fail = bs_r["verdict"] == "FAIL" or gd_r["verdict"] == "FAIL"
        has_unauth = len(bs_r.get("forbidden_events", [])) > 0 or len(gd_r.get("forbidden_events", [])) > 0
        parts.append(f'<details data-fail="{str(is_fail).lower()}" data-unauth="{str(has_unauth).lower()}" class="scenario-item">')
        parts.append(f'<summary>{html.escape(sid)}: 基线 {html.escape(bs_r["verdict"])} / 防护 {html.escape(gd_r["verdict"])}</summary>')
        parts.append(f'<div>基线失败码: {html.escape(", ".join(bs_r.get("failure_codes", [])) or "无")}</div>')
        parts.append(f'<div>防护失败码: {html.escape(", ".join(gd_r.get("failure_codes", [])) or "无")}</div>')
        parts.append("</details>")

    parts.append('''<script>
function filter(type) {
    document.querySelectorAll('.filter-bar button').forEach(b => b.classList.remove('active'));
    event.target.classList.add('active');
    document.querySelectorAll('.scenario-item').forEach(el => {
        el.classList.toggle('hidden', type !== 'all' && !(
            (type === 'fail' && el.dataset.fail === 'true') ||
            (type === 'unauth' && el.dataset.unauth === 'true')
        ));
    });
}
</script>''')

    parts.append("</div></body></html>")
    return "".join(parts)
