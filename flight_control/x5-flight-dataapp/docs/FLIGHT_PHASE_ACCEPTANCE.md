# 飞行阶段离线验收与 CI/CD

## 边界

本模块只做离线/仿真状态识别和 `disarm_ready` 建议，不打开飞控串口，不申请控制租约，不解锁，不输出电机或断电命令。仿真通过不等于实机安全通过。

输出证据必须保留：

- `offline_only=true`、`simulated=true`（仿真输入）
- `hardware_qualified=false`
- `flight_qualified=false`
- `bench_safety_qualified=false`

## 状态语义

- `DISARMED`：新鲜心跳报告未解锁。
- `ARMED_GROUND`：已解锁但尚未建立飞行上下文，且处于近地稳定状态。
- `CLIMB`：持续垂直上升，默认阈值为 `+0.35 m/s`。
- `HOVER`：高度至少 `0.5 m`，垂直速度不超过 `0.25 m/s`，水平速度不超过 `0.35 m/s`。
- `DESCENT`：下降速度超过 `0.35 m/s`，且尚未进入近地着陆段。
- `LANDING`：处于下降/飞行上下文并进入近地着陆段。
- `TOUCHDOWN_CANDIDATE`：向下测距、低垂直/水平速度、姿态和角速度连续稳定 `0.75 s`，且接触前下降速度不超过 `0.60 m/s`。硬冲击会否决本次平稳触地候选。
- `LANDED`：已经建立飞行上下文，有平稳触地证据，并收到新鲜 `EXTENDED_SYS_STATE.landed_state=ON_GROUND`。仅有低高度、PWM 或 `ON_GROUND` 任一项均不够。
- `STALE/UNKNOWN`：心跳陈旧、持续速度冲突或输入不足，不能沿用旧的触地/上锁建议。

分段同时保存 `start_s`（运动证据开始）和 `detected_s`（去抖完成后的实际判定），验收延迟使用后者，不能用回溯时间掩盖延迟。

`disarm_ready` 还必须处于 `LANDED`，并保持低输出和稳定运动 `1 s`。它只是建议。断电前必须先由飞控完成上锁，再由人员确认螺旋桨已经停止；系统不直接断电。

## 输入健康门禁

- 默认只使用 `source_system=1`、`source_component=1` 且 CRC 已验证的帧。
- NaN/Inf 不更新状态；未知来源、未验证帧、重复和乱序均计数。
- 心跳陈旧阈值 `1.5 s`，运动数据 `0.3 s`，飞控落地状态 `1.5 s`。
- 两套垂直速度差超过 `0.30 m/s` 时立即清除触地/上锁计时；持续 `0.3 s` 进入 `UNKNOWN`。
- 当前离线分析器拒绝乱序记录，尚未实现 250 ms 重排序缓冲；因此“受损乱序与清洁基线一致”不能作为已通过项目。

## 可量化离线门槛

正常仿真任务真值包括：2 s 解锁、4 s 上升、8 s 悬停、13 s 下降、17 s 最后进近、19 s 稳定触地、21 s 模拟飞控确认、24 s 上锁。

- 上升/悬停/下降/着陆/落地：每种转换 P95 绝对边界误差 `<=0.8 s`，最大 `<=1.1 s`。
- 触地候选：相对最终稳定接触起点不得提前，P95 延迟 `<=0.8 s`，最大 `<=1.0 s`。
- `DISARM_READY` 必须晚于触地候选和飞控 `ON_GROUND`，标称场景判定时间为 `22.4 s`，允许误差 `±0.2 s`。
- `malformed=0`、`unverified=0`、`source_rejected=0`。
- 正常、无测距、硬冲击、速度冲突、数据陈旧、低高度下降场景：错误 `LANDED=0`、错误 `DISARM_READY=0`。
- PR 噪声回归超过 10,000 帧；丢包、重复、乱序必须被计数，时间不得倒退。

这些数字是当前合成场景的功能门槛，不是实机触地率。现有 30 秒真实日志没有飞行或触地真值，只用于静止/未解锁回归。

## CI/CD 分层

### PR 与推送

- 保留 C++ 构建、CTest、SSH/集成、ASan/UBSan 和原有 loopback 基准。
- 运行飞行阶段单元测试、一次完整仿真和边界验收。
- 运行原生 MuJoCo 接触测试，使用固定 `mujoco==3.8.1`。
- 上传仿真、分析和验收 JSON，以及 MuJoCo 报告。

### main

- 在 PR 门禁之上运行 100 个确定性任务周期。
- 保存逐段、逐事件结果；所有周期都必须通过，不能选择最好一次。

### nightly

- 运行 300 个确定性任务周期及 MuJoCo 动力学回归。
- 后续增加独立标注的弹跳、复飞、低高度悬停、长时间非接地和 SITL 数据集后，才能统计更广泛的候选误报/漏报。

100/300 个周期是当前确定性回归规模，不是 100/300 次独立真实飞行，也不能据此给出实机统计置信度。

### 发布边界

CI 只能产生 **offline algorithm release candidate**。完整 S600 发布仍需目标硬件性能、串口单一 owner、失效保护、台架安全和硬件在环证据。CI 不自动部署 X5，不执行真实 arm/disarm 或电机操作。

## MuJoCo 证据

`python/x5_mavlink/models/s600_quad.xml` 是未标定的 1.4 kg 垂向滑轨模型，使用四个起落架接触点和总升力执行器。`landing_dynamics.py` 实际执行 `mj_step`，独立记录首次接触、稳定接触、冲击速度和接触力，再生成带遥测延迟的 MAVLink 数据。

它能验证坐标符号、阶段状态机、接触后事件顺序和软件集成，不能验证真实 S600 的质量惯量、电机拉力、气动、地面效应、ArduPilot EKF/着陆逻辑或真实起落架参数。全面六自由度、SITL 和实机标定仍是后续工作。

## 本地命令

```bash
./scripts/run_flight_phase_acceptance.sh 1
./scripts/run_flight_phase_acceptance.sh 100

PYTHONPATH=python /home/li/microban-training/mjlab_microban/.venv/bin/python \
  -m unittest discover -s tests/dynamics -p 'test_*.py' -v

PYTHONPATH=python /home/li/microban-training/mjlab_microban/.venv/bin/python \
  scripts/validate_landing.py --output generated/mujoco-landing-report.json
```
