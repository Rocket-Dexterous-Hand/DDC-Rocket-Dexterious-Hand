# Rocket Dexterous Hand｜最后一米抓取

项目围绕机器人接近桌面目标后的抓取动作展开。抓取实验使用双目示教数据训练策略，在仿真中评估候选动作，并通过独立回合记录复核结果。配套工程覆盖视频场景重建、RGB-D 视觉定位、RDK X5 相机测试与飞控遥测。各模块可独立运行。

组织主页：https://github.com/Rocket-Dexterous-Hand

## 按功能查找源码

### 场景重建与抓取仿真

| 仓库 | 功能 | 内容 |
| --- | --- | --- |
| [video-to-simready](https://github.com/Rocket-Dexterous-Hand/video-to-simready) | 场景重建 | 从视频重建三维场景，为仿真实验准备资产。 |
| [Last-Meter-Grasp](https://github.com/Rocket-Dexterous-Hand/Last-Meter-Grasp) | 抓取策略 | 双目示教、SmolVLA 训练、候选动作评分及 MuJoCo / Isaac Sim 评估。 |
| [Grasp-Evaluation-Reports](https://github.com/Rocket-Dexterous-Hand/Grasp-Evaluation-Reports) | 实验核验 | 核对独立回合、复算候选动作能量，生成评估报告与演示素材。 |

### 视觉定位与板端测试

| 仓库 | 功能 | 内容 |
| --- | --- | --- |
| [Rocket_UAV_Autopilot](https://github.com/Rocket-Dexterous-Hand/Rocket_UAV_Autopilot) | 离线视觉定位 | 用 RGB-D 帧估计相机相对位姿，输出轨迹 CSV。 |
| [RDK-X5-Optical-Flow](https://github.com/Rocket-Dexterous-Hand/RDK-X5-Optical-Flow) | 板端视觉 | 从 X5 摄像头读取画面，测量光流跟踪保留率与处理延迟。 |

### 设备通信与遥测数据

| 仓库 | 功能 | 内容 |
| --- | --- | --- |
| [x5-control](https://github.com/Rocket-Dexterous-Hand/x5-control) | 多客户端接入 | 通过 SSH 登录后管理客户端会话、控制租约与旁路观察。 |
| [mavlink-diagnostics](https://github.com/Rocket-Dexterous-Hand/mavlink-diagnostics) | 通信诊断 | 读取 MAVLink 心跳、版本和参数，检查串口与遥测连接。 |
| [x5-mavlink-bridge](https://github.com/Rocket-Dexterous-Hand/x5-mavlink-bridge) | 遥测桥接 | 解析串口遥测，通过本地 UDP 分发，并记录 JSONL。 |
| [x5-flight-dataapp](https://github.com/Rocket-Dexterous-Hand/x5-flight-dataapp) | 数据分析 | 处理遥测记录，识别飞行阶段，提供示例数据与离线模拟。 |

### 组织与文档

| 仓库 | 功能 | 内容 |
| --- | --- | --- |
| [.github](https://github.com/Rocket-Dexterous-Hand/.github) | 组织首页 | 维护组织 Overview 的公开介绍和项目导航。 |
| [Project-Overview](https://github.com/Rocket-Dexterous-Hand/Project-Overview) | 组织总览 | 该仓库汇总模块、源码地址及可在普通电脑上运行的示例。 |

## 外部协作入口

- [Video2Sim-for-Hackathon](https://github.com/nsdrbonseki/Video2Sim-for-Hackathon)：协作者的 Video2Sim 黑客松仓库，代码正在陆续提交。
- [MissionGet 机器人工作台](https://www.missionget.com/wb/robot)：设备工作台入口，具体设备按平台权限访问。

## 离线复现：用 10 帧图像估计相机轨迹

准备 Git 和 Python 3.12，在虚拟环境中执行。样例图像、深度数组与参考结果随定位仓库提供。

```bash
git clone https://github.com/Rocket-Dexterous-Hand/Rocket_UAV_Autopilot
cd Rocket_UAV_Autopilot
python -m pip install -r requirements-ci.txt
python rgbd_odometry.py --self-test
python rgbd_odometry.py --sequence synthetic --motion-gate --output poses.csv
```

打开 `poses.csv`，查看 `pose_valid=1` 的行。`x_m`、`y_m`、`z_m` 表示相机相对本段起点的位置，单位为米。可对照随库的 `synthetic-poses-gated.csv`：参考轨迹最后一帧的 `x_m` 约为 0.256 米。

## 查看抓取训练与评估源码

```bash
git clone https://github.com/Rocket-Dexterous-Hand/Last-Meter-Grasp
cd Last-Meter-Grasp
python -m zipfile -t source.zip
python -m zipfile -e source.zip source
```

阅读 `source/实验工程/运行说明.md`，训练入口为 `实验工程/isaac_urdf_v2/train.py`，MuJoCo 评估入口为同目录的 `mujoco_benchmark.py`。公开源码包可直接解压检查；复现完整训练与抓取回放还需配套场景、数据集、模型权重和兼容的仿真环境。
