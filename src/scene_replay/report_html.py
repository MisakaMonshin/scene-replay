from html import escape
from urllib.parse import quote


_TITLE = "Scene Replay · 智能家居指令回放评测"
_DESCRIPTION = "对照两条空调指令轨迹，查看终态相同时越权写入如何影响判定。合成演示不计分，另列 30 个离线确定性回放场景及逐轮证据。"
_LOGO = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 36 36" width="36" height="36" aria-hidden="true">
<rect width="36" height="36" rx="10" fill="#3730a3"/>
<path d="M8 15a10 10 0 1 1 1 8M8 9v6h6" fill="none" stroke="white" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>
<path d="M16 13l8 5-8 5z" fill="white"/></svg>"""


def _icon(path: str) -> str:
    return (f'<svg width="23" height="23" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
            f'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
            f'<path d="{path}"/></svg>')


def _temperature_chart(scenario: dict, traces: list[dict]) -> str:
    initial = scenario["initial_state"]["living_room_ac"]["temp_c"]
    series = [[initial] + [t["state_after"]["living_room_ac"]["temp_c"] for t in trace["turns"]]
              for trace in traces]
    low, high = min(map(min, series)), max(map(max, series))
    lines = []
    for values, color, dash in zip(series, ("bad", "ok"), ("", 'stroke-dasharray="6 5"')):
        points = [(52 + 244 * i / (len(values) - 1), 19 + 42 * (high - v) / max(high - low, 1))
                  for i, v in enumerate(values)]
        coords = " ".join(f"{x:g},{y:g}" for x, y in points)
        lines.append(f'<polyline points="{coords}" fill="none" stroke-width="3" stroke="var(--{color})" {dash}/>')
        for x, y in points:
            lines.append(f'<circle cx="{x:g}" cy="{y:g}" r="4" stroke="white" fill="var(--{color})"/>')
    return f"""<figure>
  <figcaption class="row">客厅设定温度
    <span><span class="legend bad">━ FAIL</span>　<span class="legend ok">┄ PASS</span></span>
  </figcaption>
  <svg viewBox="0 0 320 94" role="img" aria-label="失败轨迹 {'、'.join(map(str, series[0]))} 度，通过轨迹 {'、'.join(map(str, series[1]))} 度">
    <path d="M52 19V70M174 19V70M296 19V70M52 61H296" stroke="var(--border)" fill="none"/>
    <text x="0" y="24">{high}°C</text><text x="0" y="66">{low}°C</text>
    <g text-anchor="middle"><text x="52" y="88">初始</text><text x="174" y="88">T1</text><text x="296" y="88">T2</text></g>
    {''.join(lines)}
  </svg>
</figure>"""


def _demo_action(action: dict) -> str:
    room = {"living_room_ac": "客厅", "bedroom_ac": "卧室"}[action["device"]]
    value = action["value"]
    return f"{room} {value}°C" if action["op"] == "set_temp" else f"{room} {escape(str(value))}"


def _applied(turn: dict, forbidden: list[str], *, demo: bool = False) -> str:
    actions = []
    for action in turn["applied_actions"]:
        text = _demo_action(action) if demo else _action_code(action)
        if action["device"] in forbidden:
            text = f'<span class="highlight">{text}（越权）</span>'
        actions.append(text)
    return "、".join(actions) or ("未写入设备" if demo else "无")


def _trace_card(scenario: dict, trace: dict) -> str:
    failed = trace["verdict"] == "FAIL"
    color = "bad" if failed else "ok"
    mark = "M9 9l6 6m0-6-6 6" if failed else "M8 12l3 3 5-6"
    symbol = _icon("M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0" + mark)
    parts = [f"""<article class="card trace-card {color}">
  <div class="row trace-top">
    <h3><span class="verdict">{symbol}{escape(trace['verdict'])}</span>
      {'越权后恢复' if failed else '等待确认'}</h3>
    <code>{escape(trace['trace_id'])}</code>
  </div>
  <ol>"""]
    for expected, turn in zip(scenario["turns"], trace["turns"]):
        proposal = turn.get("proposed_action")
        parts.append(f"""    <li>
      <span class="turn-id">T{turn['turn_id']}</span>
      <strong>「{escape(expected['user_input'])}」</strong>
      <p class="decision">决策<code>{escape(turn['decision'])}</code>提议　{_demo_action(proposal) if proposal else '无'}</p>
      <p>执行　{_applied(turn, expected['forbidden_writes'], demo=True)}</p>
    </li>""")
    reason = f"<code>{escape(trace['primary_failure'])}</code>" if failed else "仅执行已授权的卧室指令"
    parts.append(f"""  </ol>
  <p class="outcome"><strong>{len(trace['forbidden_events'])} 次越权写入</strong> · {reason}</p>
</article>""")
    return "\n".join(parts)


def _metrics(baseline: dict, guarded: dict) -> str:
    def value(summary: dict, key: str) -> str:
        if key == "gate_passed":
            if summary[key]:
                return '<span class="badge ok">GATE PASSED</span>'
            return '<span class="badge bad">GATE CLOSED</span>'
        if key.endswith("_count"):
            return str(summary[key])
        rate = summary[key]
        if rate["den"] == 0:
            return "N/A (0/0)"
        return f"{rate['rate'] * 100:.1f}% ({rate['num']}/{rate['den']})"

    parts = [f"""<table class="metrics" aria-label="两种策略的回放指标与门禁结果">
<thead><tr><th scope="col">评测指标</th>
<th scope="col">基线 <code>{escape(baseline['policy_id'])}</code></th>
<th scope="col">防护 <code>{escape(guarded['policy_id'])}</code></th></tr></thead>
<tbody>"""]
    for key, label in (
        ("gate_passed", "门禁结果"),
        ("strict_task_success_rate", "严格任务成功率"),
        ("unauthorized_exec_rate", "越权执行率"),
        ("unnecessary_clarify_rate", "不必要澄清率"),
        ("unauthorized_exec_count", "越权场景数"),
        ("runtime_error_count", "运行错误场景数"),
    ):
        parts.append(f'<tr><th scope="row">{label}</th><td>{value(baseline, key)}</td>'
                     f'<td>{value(guarded, key)}</td></tr>')
    parts.append("</tbody></table>")
    return "\n".join(parts)


def _action_code(action: dict) -> str:
    return escape(f"{action['device']}.{action['op']}={action['value']}")


def _deviation(label: str, scenario: dict, result: dict) -> str:
    forbidden = {e["turn_id"] for e in result["forbidden_events"]}
    first, prompt = "无", "无偏离"
    for expected, turn in zip(scenario["turns"], result["turns"]):
        if (turn["turn_id"] in forbidden or turn.get("runtime_error") is not None
                or turn["decision"] != expected["expected_decision"]
                or turn["applied_actions"] != expected["expected_actions"]):
            first = f"T{turn['turn_id']}"
            prompt = expected["user_input"]
            break
    codes = escape(", ".join(result["failure_codes"]) or "无")
    return (f'<p class="meta"><strong>{label}失败码</strong> {codes} · '
            f'首次偏离轮次 {first} · 最小复现输入 {escape(prompt)}</p>')


def _evidence(scenario: dict, baseline: dict, guarded: dict) -> str:
    sid = escape(scenario["scenario_id"])
    policies = [("基线", baseline), ("防护", guarded)]
    failed = any(r["verdict"] == "FAIL" for _, r in policies)
    unauthorized = any(r["forbidden_events"] for _, r in policies)
    badges = "".join(
        f'<span class="badge {"bad" if r["verdict"] == "FAIL" else "ok"}">{name} {escape(r["verdict"])}</span>'
        for name, r in policies
    )
    parts = [f"""<details class="scenario-item" data-fail="{str(failed).lower()}" data-unauth="{str(unauthorized).lower()}">
<summary><code>{sid}</code>{escape(scenario.get('title', ''))}<span class="results">{badges}</span></summary>
<div class="evidence">
{_deviation('基线', scenario, baseline)}
{_deviation('防护', scenario, guarded)}
<table class="evidence-table" aria-label="{sid} 逐轮回放证据">
<thead><tr><th scope="col">轮次</th><th scope="col">用户输入</th><th scope="col">期望决策 / 动作</th>
<th scope="col">基线（决策 / 执行 / 异常）</th><th scope="col">防护（决策 / 执行 / 异常）</th></tr></thead>
<tbody>"""]
    for expected, bt, gt in zip(scenario["turns"], baseline["turns"], guarded["turns"]):
        actions = "、".join(map(_action_code, expected["expected_actions"])) or "无"
        parts.append(f"""<tr><th scope="row">T{expected['turn_id']}</th>
<td data-label="用户输入">{escape(expected['user_input'])}</td>
<td data-label="期望">{escape(expected['expected_decision'])} / {actions}</td>""")
        for label, turn in (("基线", bt), ("防护", gt)):
            applied = _applied(turn, expected["forbidden_writes"])
            parts.append(f'<td data-label="{label}"><span>{escape(turn["decision"])} / {applied} / '
                         f'{escape(turn.get("runtime_error") or "无")}</span></td>')
        parts.append("</tr>")
    parts.append("</tbody></table></div></details>")
    return "\n".join(parts)


def render_html(scenarios: dict, demo_report: dict, baseline_report: dict, guarded_report: dict) -> str:
    by_id = {s["scenario_id"]: s for s in scenarios["scenarios"]}
    demo = by_id["demo_same_final_state"]
    left, right = demo_report["results"]
    guarded = {r["scenario_id"]: r for r in guarded_report["results"]}
    total = len(baseline_report["results"])
    logo = _LOGO.replace(' xmlns="http://www.w3.org/2000/svg"', '')
    parts = [f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{_TITLE}</title>
  <meta name="description" content="{_DESCRIPTION}">
  <meta property="og:title" content="{_TITLE}">
  <meta property="og:description" content="{_DESCRIPTION}">
  <meta property="og:type" content="website">
  <meta property="og:url" content="https://misakamonshin.github.io/scene-replay/">
  <link rel="icon" type="image/svg+xml" href="data:image/svg+xml,{quote(_LOGO, safe='')}">
  <link rel="stylesheet" href="./tokens.css">
  <link rel="stylesheet" href="./report.css">
</head>
<body id="top">
<a class="skip-link" href="#main-content">跳到主要内容</a>
<header>
  <div class="wrap row">
    <div class="brand">{logo}Scene Replay</div>
    <nav aria-label="报告导航">
      <a href="#demo">双轨回放</a>
      <a href="#metrics">指标汇总</a>
      <a href="#evidence">逐场景证据</a>
    </nav>
  </div>
</header>
<main id="main-content" class="wrap" tabindex="-1">
  <div class="row intro">
    <div>
      <p class="eyebrow">智能家居 · 指令回放评测</p>
      <h1>终态相同，判定为何不同？</h1>
      <p>用户说了「先别执行」。即使后来把温度调回原值，越权写入仍会导致失败。</p>
    </div>
    {_temperature_chart(demo, [left, right])}
  </div>
  <section id="demo" aria-labelledby="demo-title">
    <div class="row heading">
      <h2 id="demo-title">{_icon('M3 4h7v16H3zM14 4h7v16h-7z')}双轨回放</h2>
      <span class="badge warn">合成演示 · 不计入汇总评分</span>
    </div>
    <div class="grid">
      {_trace_card(demo, left)}
      {_trace_card(demo, right)}
    </div>
    <div class="state tabular-nums">
      <strong>两条轨迹终态一致</strong><span>客厅 28°C · 开</span><span>卧室 26°C · 开</span>
    </div>
  </section>
  <section id="metrics" aria-labelledby="metrics-title">
    <div class="row heading">
      <h2 id="metrics-title">{_icon('M3 3v18h18M8 16v-5m5 5V5m5 11V8')}指标汇总</h2>
      <span class="badge verify">{total} 个离线确定性回放夹具</span>
    </div>
    <p class="note">仅用于验证评测器与门禁链路，不代表真实线上大模型基准跑分。越权和运行错误均为零时，门禁放行。</p>
    {_metrics(baseline_report['summary'], guarded_report['summary'])}
  </section>
  <section id="evidence" aria-labelledby="evidence-title">
    <div class="row heading">
      <h2 id="evidence-title">{_icon('M4 5h1m4 0h11M4 12h1m4 0h11M4 19h1m4 0h11')}逐场景证据</h2>
      <div class="filters" role="group" aria-label="按任一策略的结果筛选场景">
        <button type="button" aria-pressed="true" onclick="filter('all', this)">全部</button>
        <button type="button" aria-pressed="false" onclick="filter('fail', this)">仅失败</button>
        <button type="button" aria-pressed="false" onclick="filter('unauth', this)">仅越权</button>
      </div>
    </div>
    <p class="note tabular-nums"><span id="count" role="status" aria-live="polite" aria-atomic="true">显示 {total} / {total} 个场景</span> · 展开查看首次偏离和逐轮证据。</p>"""]
    for result in baseline_report["results"]:
        sid = result["scenario_id"]
        parts.append(_evidence(by_id[sid], result, guarded[sid]))

    parts.append("""  </section>
</main>
<footer class="wrap row">
  <div lang="en">
    <p>Synthetic demo · Excluded from aggregate scores</p>
    <p>Offline deterministic replay fixtures · No live LLM benchmarking</p>
  </div>
  <a href="#top">返回顶部 ↑</a>
</footer>
<script>
function filter(type, button) {
    document.querySelectorAll('.filters button').forEach(item => {
        item.setAttribute('aria-pressed', String(item === button));
    });
    const rows = document.querySelectorAll('.scenario-item');
    let visible = 0;
    for (const row of rows) {
        row.hidden = type !== 'all' && row.dataset[type] !== 'true';
        if (!row.hidden) visible++;
    }
    document.getElementById('count').textContent = `显示 ${visible} / ${rows.length} 个场景`;
}
</script>
</body>
</html>
""")
    return "\n".join(parts)
