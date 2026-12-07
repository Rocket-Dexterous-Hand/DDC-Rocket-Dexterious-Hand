"""Plan and record one perspective walkthrough with InternScenes trajectory_tools."""
import argparse
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation


def export_recording(render, output, fps):
    poses = json.loads((render / "camera_poses.json").read_text())
    rgb = render / "rgb"
    if not poses or {p.name for p in rgb.glob("*.jpg")} != {f"{i}.jpg" for i in range(len(poses))}:
        raise ValueError(f"RGB frame sequence does not match {len(poses)} camera poses in {rgb}")
    intrinsics = json.loads((render / "camera_intrinsic_rgb.json").read_text())
    # Isaac world camera axes are forward X, left Y, up Z. OpenCV uses right, down, forward.
    cv_to_isaac = np.array([[0, 0, 1], [-1, 0, 0], [0, -1, 0]])
    frames = []
    for index, (position, wxyz) in enumerate(poses):
        transform = np.eye(4)
        transform[:3, :3] = Rotation.from_quat(np.roll(wxyz, -1)).as_matrix() @ cv_to_isaac
        transform[:3, 3] = position
        frames.append({"frame": index, "camera_to_world": transform.tolist()})

    video = output / "walk.mp4"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-n", "-framerate", str(fps),
                    "-start_number", "0", "-i", str(rgb / "%d.jpg"), "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", str(video)], check=True)
    probe = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0",
                                     "-count_frames", "-show_entries",
                                     "stream=width,height,nb_read_frames", "-of", "json", str(video)])
    stream = json.loads(probe)["streams"][0]
    if int(stream["nb_read_frames"]) != len(frames):
        raise ValueError("Encoded video and camera track have different frame counts")
    camera = dict(width=stream["width"], height=stream["height"], fps=fps, K=intrinsics, frames=frames)
    (output / "camera.json").write_text(json.dumps(camera, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--internscenes", required=True, type=Path, help="InternScenes source checkout")
    parser.add_argument("--data-dir", required=True, type=Path, help="Extracted data/source root")
    parser.add_argument("--dataset", required=True)
    parser.add_argument("--part", type=int, default=1)
    parser.add_argument("--usd", type=int, required=True)
    parser.add_argument("--scene", required=True)
    parser.add_argument("--isaac-python", type=Path, required=True, help="Isaac Sim python.sh or interpreter")
    parser.add_argument("--output", required=True, type=Path, help="New recording directory")
    parser.add_argument("--fps", type=int, default=10)
    args = parser.parse_args()
    if args.fps < 1:
        parser.error("--fps must be positive")
    repo = args.internscenes.resolve()
    source = args.data_dir.resolve()
    output = args.output.resolve()
    group = ["--dataset", args.dataset, "--part", str(args.part), "--usd", str(args.usd)]
    scene = Path(args.dataset) / f"part{args.part}" / f"{args.usd}_usd" / args.scene
    if len(list((source / scene).glob("*.usd"))) != 1:
        parser.error(f"Expected one scene USD directly under {source / scene}")
    output.mkdir(parents=True, exist_ok=False)
    work = output / "work"
    trajectory = work / "poses"
    subprocess.run([sys.executable, "trajectory_tools/generate_trajectory.py", *group,
                    "--config", "trajectory_tools/configs/trajectory/strategy/astar_nav.yaml",
                    "--specific", args.scene, "--scene-dir", str(source), "--output-dir", str(trajectory),
                    "--cache-dir", str(work / "cache"), "--override", "camera.sample_number=1"],
                   cwd=repo, check=True)
    if not any((trajectory / scene / "astar_nav").glob("f*_t*.json")):
        raise RuntimeError(f"No navigable trajectory generated for {scene}")
    subprocess.run([str(args.isaac_python.resolve()), "trajectory_tools/render_trajectory.py", *group,
                    "--scene", args.scene, "--data-dir", str(source), "--trajectory-dir", str(trajectory),
                    "--output-dir", str(work / "render"), "--strategy", "astar_nav",
                    "--trajectory-index", "0", "--rgb", "--no-video"], cwd=repo, check=True)
    tracks = list((work / "render" / scene / "astar_nav").glob("*/camera_poses.json"))
    if len(tracks) != 1:
        raise RuntimeError(f"Expected one rendered trajectory, found {len(tracks)}")
    export_recording(tracks[0].parent, output, args.fps)


if __name__ == "__main__":
    main()
