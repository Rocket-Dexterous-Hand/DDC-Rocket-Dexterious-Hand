# VideoGenPipe

输入室内漫游视频和逐帧相机参数，输出带纹理的 Blender 场景及预览图。SLAM3R 估计点云，SpatialLM 提出结构和物体框，VLM 复核多帧证据。SAM3 提取实例遮罩，SAM 3D Objects 生成网格，Blender 按估计框等比缩放、放置和渲染。

## 安装路径与上游下载

在本仓库根目录运行。先准备 Git 和 Hugging Face CLI（`hf`）。下面的脚本会克隆五个上游项目，并可单独下载模型权重。场景数据仍由你在下一节按需下载，已有数据可直接用于录制。

```bash
cp -n .env.example .env
# 编辑 .env，填写本机 Isaac Sim 解释器、VLM 配置，以及需要覆盖的路径
bash setup/dependencies.sh paths
bash setup/dependencies.sh repos
# 先取得 SAM3、SAM 3D Objects 的模型访问权限，并用 hf auth login 或 HF_TOKEN 认证
bash setup/dependencies.sh models
source setup/config.sh
```

`all` 可一次执行 `repos` 和 `models`。重复运行 `repos` 会沿用已有 checkout。默认目录相对于本仓库根目录；可以在 .env 里分别设置 V2S_UPSTREAM、V2S_MODELS 和 V2S_ENVS。运行 pipeline 时会自动加载这套配置。

| 组件 | 源码目录 | 权重位置 | 默认 Python 环境前缀 |
| --- | --- | --- | --- |
| InternScenes 轨迹工具 | upstream/InternScenes | — | envs/trajectory |
| SLAM3R | upstream/SLAM3R | models/hub（Hugging Face 缓存） | envs/slam3r |
| SpatialLM | upstream/SpatialLM | models/spatiallm | envs/spatiallm |
| SAM3 | upstream/sam3 | models/sam3/sam3.pt | envs/sam3 |
| SAM 3D Objects | upstream/sam-3d-objects | models/sam3d/checkpoints/pipeline.yaml 及同目录权重 | envs/sam3d |

**Python 和系统依赖**：下载完成后，按各 checkout 的安装说明分别创建环境、安装与本机 CUDA 匹配的依赖。使用 Conda 时可将上游命令的环境名换为表中的前缀（例如 `conda create -p "$V2S_ENVS/slam3r" python=3.11 cmake=3.14.0`）。已有环境可在 .env 直接指定对应的解释器，变量名见 `paths` 输出。录制需要 Isaac Sim、FFmpeg 和 ffprobe，组装和渲染需要 PATH 中的 Blender。

- InternScenes、SLAM3R、SpatialLM 和 SAM3 的安装说明在各 checkout 的 README.md。SLAM 环境还需 numpy、opencv-python、Pillow、requests、plyfile。单独获取 SAM3 源码与权重可运行 `bash setup/dependencies.sh sam3`。准备好 SAM3 的 PyTorch 环境后，运行 `bash setup/sam3.sh` 安装其 Python 包。
- SAM 3D Objects 的环境、原生扩展及补丁按 `upstream/sam-3d-objects/doc/setup.md` 的环境安装部分执行。统一下载脚本已经把 checkpoint 放到表中的位置。

## 获取示例场景

在装有 huggingface_hub 的环境中运行以下命令。脚本按 Hugging Face 仓库路径检索，下载时使用检索返回的完整路径，支持用 HF_TOKEN 环境变量认证。

```bash
python examples/internscenes.py --search Synthetic
python examples/internscenes.py --download '<检索返回的完整文件路径>' --output data/internscenes
```

下载粒度是仓库中的单个文件。若结果为分卷或压缩包，需取得对应卷和场景依赖，再按上游说明解包。录制示例使用解包后的 USD 场景和关联材质。JSON 的 K 是 3×3 像素内参，frames 与原视频帧一一对应，每项含 OpenCV 坐标约定的 4×4 camera_to_world，世界坐标以米为单位，Z 向上。[InternScenes 数据集](https://huggingface.co/datasets/InternRobotics/InternScenes) · [轨迹及渲染工具](https://github.com/InternRobotics/InternScenes/tree/main/trajectory_tools)

## 录制漫游视频

使用安装了 InternScenes 轨迹工具依赖的 Python 运行示例，传入 Isaac Sim 的解释器。需要 FFmpeg 和 ffprobe。下例选择 part1/8_usd/0001；请按实际下载的场景替换编号。data-dir 指向包含数据集名称目录的那一层。

```bash
"$TRAJECTORY_PYTHON" examples/record_internscenes.py \
  --internscenes "$INTERNSCENES_DIR" --data-dir /path/to/data/source \
  --dataset InternScenes-Synthetic --part 1 --usd 8 --scene 0001 \
  --isaac-python "$ISAAC_PYTHON" --output data/recording

# 完成模型环境配置后运行
bash pipeline/run.sh data/recording/walk.mp4 data/recording/camera.json room
```

脚本调用上游 astar_nav 生成动线，用 Isaac Sim 录制第一条轨迹的透视 RGB 帧，默认每秒 10 帧。输出目录需为新目录。work/ 中保留原始轨迹、渲染帧及内参，脚本核对视频帧数后写出 OpenCV 坐标约定的 camera.json。

## 运行与迭代

```bash
bash pipeline/run.sh data/walk.mp4 data/camera.json room
bash pipeline/run.sh data/walk.mp4 data/camera.json room --from assemble
bash pipeline/run.sh data/walk.mp4 data/camera.json room --from review --to review
```

第三个参数是实验名。上例的场景、渲染图和中间产物都保存在仓库的 `result/room/`，续跑时使用同一实验名。也可以显式传入目录路径。

阶段按 frames → slam → spatial → review → segment → generate → localize → assemble → texture 执行。两个边界均包含在内。使用同一个实验目录和同一对输入，所选范围内会重新计算。单独修改 review.json 后，从 segment 继续即可更新遮罩、资产、组装和贴图。更换视频或位姿时请使用新的实验目录。

组装结果为 room.blend 和 room.png，最终贴图结果为 textured/room.blend 和 textured/room.png。复核与纹理选择会向 VLM_BASE_URL 配置的视觉接口发送候选图像，使用环境中的 IAIE_TOKEN 认证。

当前组装及纹理采样面向轴对齐的墙面和地面，家具支持落地和吊装。吊装点以实例遮罩上边缘的估计位置向天花板投射，相机视野截断吊具时可能产生偏差。

## 服务区视频重建与采样

`bash pipeline/service_area/run.sh video/服务区.mp4 experiment_01 42` 将结果写入 `result/experiment_01/`。最后一个参数是实例采样种子。流程使用本地模型，估计相机轨迹时假设拍摄高度 1.6 米。它依次抽帧、运行 SLAM3R 和 SpatialLM，从整帧分割置物架和纸箱，按同类物体间的三维距离合并观测，再由 SAM 3D 为每类生成一个可复用网格。

`sampled_scene/service_area.blend` 保存带原视频贴图的观测表面供核对。最终交付为 `final/service_area.blend`，主场景同时包含可编辑的地面、墙体和已定位的物体网格；同目录的两张图由此场景渲染。`sampled_scene/samples.json` 记录纹理来源帧，`sampling/layout.json` 保存实例位置、尺度、来源帧和采样种子。俯视渲染截去估计高度 2.4 米以上的表面；相机未拍到的位置可能留空。
