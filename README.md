# VideoGenPipe｜从现场视频重建黑客松会场

我把主舞台和服务区的两段现场视频重建、组装成了一个可编辑的 Blender 会场。模型中有主舞台、两侧灯架、40 张工作桌、带门的展亭，以及由弧形柜台和货架组成的服务区。下面三张图均从最终交付的同一个 Blender 场景渲染。

![会场全景，可看到舞台、两侧工作桌，以及近处相对布置的服务区和展亭](docs/preview/overview.jpg)

## 我是怎么做的

**从视频恢复场景骨架。** 我先从视频抽帧，用 SLAM3R 估计点云和相机轨迹，再用 SpatialLM 提出墙体和物体的候选框。结合多帧画面复核候选后，通过 SAM3 分割实例、SAM 3D Objects 生成网格，并在 Blender 中完成定位和组装。对于视频没有完整拍到的结构，我结合现场参考图和人工校准的布局补全，因此模型中的尺寸是场景估值。

**把现场特征还原到模型上。** 我用视频和参考照片为墙面、地面、桌布及 LED 屏取样。三面会场墙沿舞台后方和两侧灯架布置，墙上的水平灯带跨过转角。展亭则依据照片重做了短立面的浅色单门、门框和把手，并把蓝紫色印花延续到侧墙。

**让每张桌子都有自己的陈设。** 我写了带随机种子的规则采样器。中央大道两侧各有 4 排、每排 5 张桌子；每桌配 2–3 把朝向桌边的黑色椅子，实际生成了 98 把。桌面词表包含笔记本电脑、鼠标、纸质笔记本、水瓶、头戴耳机和开发板。我先让 IAIE 图像编辑模型为每个词条生成参考图，再分割前景并用 SAM 3D Objects 生成可复用的网格。采样器为每桌放一台电脑，再抽取 2–4 件配件，按旋转后的占用范围避开桌边和其他物品。本次共放置 163 件桌面物品。

![全区俯视图：可核对两侧各四排工作桌、中央大道以及下方两区的相对位置](docs/preview/overhead.jpg)

**把两段视频中的区域接到一起。** 我将独立重建的服务区网格并入主场景，对齐地面，让服务区和展亭分居会场两侧。调整两区进深和位置后，它们之间的净宽约为 8.62 米，向舞台方向接入 3.60 米宽的中央大道。弧形柜台的中点对准了展亭门的中心；从柜台后方看过去，可以直接检验这个关系。

![从弧形服务台后方向对面看，展亭的浅色单门位于柜台正前方](docs/preview/counter_to_door.jpg)

## 打开展示场景

从 [GitHub Release 下载场景包](https://github.com/nsdrbonseki/Video2Sim-for-Hackathon/releases/download/v1.0.0/VideoGenPipe-scene.zip)，解压后将其中的 `VideoGenPipe/result/` 放到本仓库根目录。在 Blender 4.5.3 中打开 `result/main_stage/combined/hall_service.blend`。模型材质已打包，打开和渲染仅需 Blender。地面、建筑、桌椅和道具可在大纲视图中选取编辑。

从仓库根目录执行以下命令，可用场景自带的三个相机重新拍摄。

```bash
blender -b result/main_stage/combined/hall_service.blend --python-exit-code 1 \
  -P examples/render_showcase.py -- result/main_stage/combined/preview
```

## 从自己的视频重建

先按[安装与录制说明](docs/pipeline.md)配置 CUDA 环境、各阶段模型和视觉服务，再运行：

```bash
bash pipeline/run.sh data/walk.mp4 auto my_scene
```

第二个参数也可传入逐帧相机 JSON。自动估计相机时，绝对尺度受拍摄高度假设影响。场景和中间结果写入 `result/my_scene/`。完整推理需要另行准备模型、输入视频与视觉接口凭据。展示场景还使用了现场参考图、人工校准的几何布局和规则采样，输入新视频时应按现场修改这些参数。

| 入口 | 用途 |
| --- | --- |
| `pipeline/run.sh` | 抽帧、SLAM3R 点云、SpatialLM 布局、视觉复核、分割、网格生成与组装 |
| `pipeline/service_area/run.sh` | 从服务区视频重建货架与柜台区域 |
| `pipeline/hackathon/` | 桌椅和桌面陈设采样、参考图材质、展亭及灯架建模 |
| `pipeline/hackathon/combine_service.py` | 读取主舞台与服务区两个 Blender 输入场景，布局、对齐并合并 |
| `texturing/` | 从视频采样墙地材质并应用至网格 |
| `examples/`、`setup/` | 示例场景录制、展示渲染和上游依赖配置 |

[陈设采样与会场构建](pipeline/hackathon/README.md)列出了专用流程的命令。主舞台构建还需原始参考照片（房间贴图、墙壁采样），这些照片及采样前的输入场景保存在实验工作区。开源模型依赖由 `setup/dependencies.sh` 获取。工作区另含独立项目 ooosplat 的 checkout，本次 Blender 管线未调用它；对应版本为 [ooosplat 882d863](https://github.com/ooolabdev/ooosplat/tree/882d863bc0a8dd2b5da74d6fedc86a7bd31a11db)。
