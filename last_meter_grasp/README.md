# 最后一米双目抓取

本项目研究机器人接近桌面目标后的抓取动作。实验用双目图像记录示教，在 SmolVLA 基座上训练动作策略，并在 MuJoCo 与 Isaac Sim 中评估。EBM 与 Boltz-Flow 模块用于对候选动作建模和评分。

## 源码入口

完整源码目录打包在根目录的 `source.zip`。解压后，`实验工程/isaac_urdf_v2/train.py` 是训练入口，`mujoco_benchmark.py` 和 `isaac_benchmark.py` 位于同一目录。原始布局、历史版本和配套工具保留在包内。

## 最小复现：验证源码包

在装有 Git 和 Python 3 的电脑上运行以下命令。该检查只使用 Python 标准库。

```bash
git clone https://github.com/techlink-fei/Last-Meter-Grasp
cd Last-Meter-Grasp
python -m zipfile -t source.zip
python -m zipfile -e source.zip source
python -m py_compile source/实验工程/isaac_urdf_v2/train.py source/实验工程/isaac_urdf_v2/mujoco_benchmark.py
```

预期结果是压缩包完整性检查通过，两个核心入口通过 Python 语法检查。

## 复现训练与仿真

按 `source/实验工程/运行说明.md` 准备 Python 3.12、相应的仿真器和训练依赖，将配套场景、示教数据与权重放回原工程约定路径。公开包提供代码；完整训练和抓取回放另外需要这些资产。使用云端求解时从环境变量读取 `METIS_API_KEY`。

## 配套项目

- [抓取回合核验与报告](https://github.com/Rocket-Dexterous-Hand/Grasp-Evaluation-Reports)
- [视频重建与仿真资产生成](https://github.com/Rocket-Dexterous-Hand/video-to-simready)
