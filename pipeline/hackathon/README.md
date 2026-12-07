# 主舞台黑客松桌面采样器

在仓库根目录执行。第一步按词表逐项调用 IAIE 图像编辑服务，生成白底单物体图并分割。第二步沿用项目的 SAM3D 入口，为每个词生成一个可复用的 GLB。第三步从视频提取当前会场的材质和舞台尺度。已有完整资产时，可以直接从第三步开始，用不同种子重新布置会场。

```bash
source setup/config.sh
out=result/main_stage/hackathon
"$SLAM_PYTHON" pipeline/hackathon/assets.py "$out"
V2S_OUTPUT="$PWD/$out" "$SAM3D_PYTHON" pipeline/generate.py
"$SLAM_PYTHON" pipeline/hackathon/video_style.py result/main_stage "$out"
"$SLAM_PYTHON" pipeline/hackathon/booth_print.py "$out"
blender -b result/main_stage/textured/room.blend --python-exit-code 1 \
  -P pipeline/hackathon/build.py -- "$out" --seed 42
```

布局坐标针对主舞台重建场景，单位为场景米。中心过道沿 X 轴，两侧分别为四排，每排五桌。每桌至少两把椅子，第三把出现概率为 50%。椅子面向座位对应的桌边，偏航在正负 9 度内均匀采样。每桌包含一台打开的电脑，并从其余五类物品中无放回抽取二至四件。根据旋转后的平面包围盒拒绝桌面越界和物品相交的样本。采样完成后，再检查桌椅之间、建筑墙面、地板边界和过道的净空。

词表在 catalog.json，尺寸按物体局部宽、深、高排列。layout.json 保存种子、词表和每张桌子的放置记录。桌面局部坐标 u 指向世界 −Y，v 指向世界 +X，物品偏航使用弧度。Blender 场景共用资产网格，每张桌子和它的陈设归在一个集合中。
