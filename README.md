# Rocket Dexterous Hand


这里汇集 RDK X5 与 ArduPilot 开发中的项目，覆盖相机感知、设备通信和飞行数据分析。你可以在电脑上回放一段轨迹，也可以接上 X5，测量摄像头的跟踪表现或检查飞控遥测。


## 项目与源码


| 仓库                                                         | 用途         | 能做什么                                                    |
| ------------------------------------------------------------ | ------------ | ----------------------------------------------------------- |
| [Rocket_UAV_Autopilot](https://github.com/Rocket-Dexterous-Hand/Rocket_UAV_Autopilot) | 离线视觉定位 | 回放 RGB-D 序列，估计相机轨迹，并用合成数据核对位姿。       |
| [RDK-X5-Optical-Flow](https://github.com/Rocket-Dexterous-Hand/RDK-X5-Optical-Flow) | 板端光流测试 | 在 X5 上读取摄像头，测量特征点跟踪保留率和处理延迟。        |
| [x5-control](https://github.com/Rocket-Dexterous-Hand/x5-control) | 多客户端接入 | 管理 SSH 登录后的客户端会话、控制权租约和旁路观察。         |
| [mavlink-diagnostics](https://github.com/Rocket-Dexterous-Hand/mavlink-diagnostics) | 飞控通信自检 | 读取 MAVLink 心跳、版本和参数，排查串口与遥测连接。         |
| [x5-mavlink-bridge](https://github.com/Rocket-Dexterous-Hand/x5-mavlink-bridge) | 遥测桥接     | 在 X5 上解析串口遥测，通过本地 UDP 分发数据，并记录 JSONL。 |
| [x5-flight-dataapp](https://github.com/Rocket-Dexterous-Hand/x5-flight-dataapp) | 飞行数据分析 | 使用示例数据查看飞行阶段，运行离线分析和着陆动力学仿真。    |


## 第一次从哪里开始？


- **手边只有电脑**　从 `Rocket_UAV_Autopilot` 自带的 `synthetic/` 序列开始，回放后用 `poses.csv` 查看相机相对起点的运动。
- **手边有 X5 和摄像头**　运行 `RDK-X5-Optical-Flow`，观察画面变化时的跟踪保留率和 P95 延迟。
- **手边有 X5 和飞控**　先用 `mavlink-diagnostics` 查看心跳，再用 `x5-mavlink-bridge` 记录遥测。想先看分析结果，可以直接浏览 `x5-flight-dataapp` 的 `demo/`。



## 抓取与仿真重建

| 源码                                                         | 用途                                 |
| ------------------------------------------------------------ | ------------------------------------ |
| [Last-Meter-Grasp](https://github.com/Rocket-Dexterous-Hand/Last-Meter-Grasp) | 双目抓取策略训练与仿真评估           |
| [Grasp-Evaluation-Reports](https://github.com/Rocket-Dexterous-Hand/Grasp-Evaluation-Reports) | 核验独立回合、复算能量、生成实验报告 |
| [video-to-simready](https://github.com/Rocket-Dexterous-Hand/video-to-simready) | 从视频重建场景并生成仿真资产         |