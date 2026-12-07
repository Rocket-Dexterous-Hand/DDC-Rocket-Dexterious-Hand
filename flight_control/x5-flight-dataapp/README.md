# X5 Flight Data App

面向 RDK X5 与 ArduPilot 开发的飞行数据处理与离线仿真项目，包含 MAVLink 遥测桥接、飞行阶段分析、着陆动力学模拟和 C++ 控制链路原型。

## 主要内容

- `python/x5_mavlink/`：MAVLink 数据处理、遥测分发、飞行阶段识别及仿真代码。
- `src/`、`include/`：C++ 控制链路原型。
- `scripts/`：仿真、离线验收、诊断和服务安装脚本。
- `demo/`：示例数据、分析结果和飞行阶段演示页面。
- `docs/`：飞行阶段验收与设备接入文档。
- `tests/`：Python、C++ 和动力学测试。

## 快速开始

在 Linux 环境下，安装 Python 3、CMake、C++20 编译器及 OpenSSL 开发文件后，可构建并运行 C++ 测试：

```bash
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build -j2
ctest --test-dir build --output-on-failure
```

运行一次飞行阶段离线仿真和验收：

```bash
./scripts/run_flight_phase_acceptance.sh 1
```

结果默认保存在 `generated/flight-phase/`。也可以直接在浏览器中打开 `demo/flight-phase-demo.html` 查看随项目提供的演示。

MuJoCo 动力学测试需要另外安装 `mujoco==3.8.1`；具体测试和验收流程参见 [飞行阶段离线验收文档](docs/FLIGHT_PHASE_ACCEPTANCE.md)。串口与服务配置请先阅读 `config/` 和 [设备接入文档](docs/SOP_S600_WIRELESS_ONBOARDING.md)。

## 使用边界

飞行阶段分析与着陆动力学验收使用离线或仿真数据，其结果不代表实机、飞行或台架安全认证。`disarm_ready` 仅为分析建议，不直接执行上锁或断电。实机连接、部署及安全验证需要单独完成；在使用串口前应确认只有一个进程占用该端口。
