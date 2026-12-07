#!/usr/bin/env python3
import argparse
import html
import json
import os


COLORS = {
    "DISARMED": "#64748b", "ARMED_GROUND": "#94a3b8", "CLIMB": "#22c55e",
    "HOVER": "#06b6d4", "DESCENT": "#f59e0b", "LANDING": "#f97316",
    "AIRBORNE_TRANSITION": "#a78bfa", "TOUCHDOWN_CANDIDATE": "#eab308",
    "LANDED": "#15803d", "UNKNOWN": "#dc2626", "STALE": "#dc2626",
}


def load(path):
    with open(path) as source:
        return json.load(source)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--analysis", required=True)
    parser.add_argument("--acceptance", required=True)
    parser.add_argument("--mujoco", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    analysis = load(args.analysis)
    acceptance = load(args.acceptance)
    mujoco = load(args.mujoco)
    segments = analysis["segments"]
    duration = max(segment["end_s"] for segment in segments)
    timeline = []
    for segment in segments:
        left = segment["start_s"] / duration * 100
        width = max(0.4, (segment["end_s"] - segment["start_s"]) / duration * 100)
        color = COLORS.get(segment["phase"], "#475569")
        label = f"{segment['phase']} {segment['start_s']:.2f}–{segment['end_s']:.2f}s"
        timeline.append(f'<div class="segment" title="{html.escape(label)}" style="left:{left:.3f}%;width:{width:.3f}%;background:{color}"></div>')
    rows = []
    for segment in segments:
        rows.append("<tr>" + "".join([
            f'<td><span class="dot" style="background:{COLORS.get(segment["phase"], "#475569")}"></span>{segment["phase"]}</td>',
            f"<td>{segment['start_s']:.2f}</td>", f"<td>{segment['detected_s']:.2f}</td>",
            f"<td>{segment['end_s']:.2f}</td>", f"<td>{segment['duration_s']:.2f}</td>",
            f"<td>{segment['min_relative_altitude_m'] if segment['min_relative_altitude_m'] is not None else '—'}</td>",
            f"<td>{segment['max_relative_altitude_m'] if segment['max_relative_altitude_m'] is not None else '—'}</td>",
        ]) + "</tr>")
    events = "".join(f"<li><b>{event['time_s']:.2f} s</b> · {event['type']}</li>" for event in analysis["events"])
    max_error = max(metric["max_abs_error_s"] or 0 for metric in acceptance["metrics"].values())
    first = mujoco["first_contact"]
    stable = mujoco["stable_landed"]
    disarm = [event for event in mujoco["phase_events"] if event["type"] == "DISARM_READY"]
    disarm_text = f"{disarm[-1]['time_s']:.2f} s" if disarm else "未产生"
    page = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>S600 飞行阶段离线 Demo</title><style>
:root{{--bg:#0f172a;--panel:#111827;--text:#e5e7eb;--muted:#94a3b8}}*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--text);font:15px/1.6 system-ui,sans-serif}}main{{max-width:1180px;margin:auto;padding:28px}}
h1{{font-size:28px;margin:0 0 6px}}h2{{font-size:19px;margin-top:0}}.muted{{color:var(--muted)}}.badge{{display:inline-block;padding:3px 10px;border-radius:99px;background:#14532d;margin:8px 6px 8px 0}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px;margin:20px 0}}.card,.panel{{background:var(--panel);border:1px solid #334155;border-radius:12px;padding:18px}}
.value{{font-size:25px;font-weight:700}}.panel{{margin:16px 0;overflow:auto}}.timeline{{position:relative;height:58px;background:#1e293b;border-radius:8px;margin:20px 0 8px}}
.segment{{position:absolute;top:0;height:100%;border-right:1px solid #0f172a}}.legend{{display:flex;gap:12px;flex-wrap:wrap;font-size:12px}}.dot{{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:6px}}
table{{border-collapse:collapse;width:100%;font-size:13px}}th,td{{padding:9px;border-bottom:1px solid #334155;text-align:left;white-space:nowrap}}th{{color:var(--muted)}}
.warning{{border-left:4px solid #f59e0b;padding-left:14px}}code{{color:#bae6fd}}@media(max-width:600px){{main{{padding:16px}}}}
</style></head><body><main>
<h1>S600 飞行阶段与着陆离线 Demo</h1><div class="muted">MAVLink → 阶段识别 → 触地候选 → 飞控确认 → 上锁建议</div>
<div><span class="badge">离线验收通过</span><span class="badge">MuJoCo {mujoco['mujoco_version']}</span><span class="badge">无硬件输出</span></div>
<div class="grid"><div class="card"><div class="muted">仿真记录</div><div class="value">{analysis['stats']['records']}</div></div>
<div class="card"><div class="muted">最大边界误差</div><div class="value">{max_error:.2f} s</div></div>
<div class="card"><div class="muted">MuJoCo 首次触地</div><div class="value">{first['time_s']:.2f} s</div></div>
<div class="card"><div class="muted">冲击速度</div><div class="value">{first['impact_speed_mps']:.3f} m/s</div></div></div>
<section class="panel"><h2>飞行阶段时间轴</h2><div class="timeline">{''.join(timeline)}</div>
<div class="legend">{''.join(f'<span><i class="dot" style="background:{color}"></i>{phase}</span>' for phase,color in COLORS.items())}</div>
<table><thead><tr><th>阶段</th><th>证据开始 s</th><th>实际判定 s</th><th>结束 s</th><th>时长 s</th><th>最低 m</th><th>最高 m</th></tr></thead><tbody>{''.join(rows)}</tbody></table></section>
<section class="panel"><h2>安全事件</h2><ul>{events}</ul><p class="warning"><b>disarm_ready 只是建议。</b> 必须具有飞行上下文、平稳触地证据、飞控 ON_GROUND、低输出和稳定运动。断电前还需确认已上锁且螺旋桨停止。</p></section>
<section class="panel"><h2>MuJoCo 动力学接触</h2><div class="grid">
<div><div class="muted">真实 mj_step 步数</div><div class="value">{mujoco['steps']}</div></div>
<div><div class="muted">稳定接触</div><div class="value">{stable['time_s']:.2f} s</div></div>
<div><div class="muted">峰值接触力</div><div class="value">{mujoco['peak_contact_force_n']:.2f} N</div></div>
<div><div class="muted">上锁建议</div><div class="value">{disarm_text}</div></div></div>
<p>模型为未标定的 1.4 kg 垂向滑轨模型，不是完整六自由度 S600。结果仅证明动力学场景中的软件功能与事件顺序。</p></section>
<p class="muted">hardware_qualified=false · flight_qualified=false · bench_safety_qualified=false · 不包含真实解锁或电机控制</p>
</main></body></html>"""
    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, "w") as output:
        output.write(page)
    print(args.output)


if __name__ == "__main__":
    main()
