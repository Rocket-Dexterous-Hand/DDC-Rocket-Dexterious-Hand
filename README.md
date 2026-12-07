# Offline RGB-D odometry baseline

Requires Python, OpenCV and NumPy. MoGe-2 inference additionally requires PyTorch and the Microsoft MoGe v2 runtime. Use an isolated environment and the official runtime instructions at https://github.com/microsoft/MoGe .

Run the geometry smoke test and the known-motion fixture:

```powershell
python rgbd_odometry.py --self-test
python rgbd_odometry.py --sequence synthetic --output synthetic-poses-new.csv
```

Generate a small MoGe-2 clip on the host, then replay it independently of model inference:

```powershell
python moge_depth.py ../TEST_VIDEO.mp4 moge-test --frames 16 --device cpu
python rgbd_odometry.py --sequence moge-test --output moge-poses.csv
```

The replay manifest contains depth_source, intrinsics_px and frames with timestamp_s, image and depth. Depth files store float arrays of optical-axis Z in meters, with NaN for invalid data. Use undistorted images and matching intrinsics. Registered depth must share the RGB pixel grid and be expressed as axial depth in the color camera frame. For Orbbec, record synchronized RGB and depth and convert the SDK depth unit using the device scale. Save camera intrinsics and the timestamp source with each sequence. A video-derived MoGe depth prior can vary in scale between frames and should be evaluated separately from hardware depth.

The CSV stores camera position and axis-angle orientation in the first camera optical frame of each segment. When tracking is rejected, the row contains no pose and a new segment starts. Distinct segments do not share a reference frame. Reprojection error is a fit diagnostic and does not estimate absolute pose error or credible pose covariance.

For PX4 integration, first validate a separate VIO-to-estimator adapter in SITL and then on an unarmed bench. Use qualified hardware-derived pose outputs with capture timestamps, calibrated camera-to-body extrinsics, a tested optical-to-body/world frame conversion, covariance, and explicit reset/degraded status. Check estimator innovations, pose signs, loss and reconnect behavior. The offline CSV is an evaluation output; it has no live flight-controller interface.

## Offline motion-gate candidate

Add `--motion-gate` to replay to reject low primary motion support or a strong competing rigid-motion fit. The option keeps the baseline behavior available for A/B comparison. The pose CSV includes the rejection reason. The gate intentionally abstains on ambiguous input. A single moving surface can still dominate the field of view and produce a plausible pose, and a common scale bias remains unobservable without independent information.

```powershell
python depth_gate_bench.py depth-gate-new.csv
python rgbd_odometry.py --sequence synthetic --output synthetic-gate-new.csv --motion-gate
```

The paired benchmark alternates run order and fixes each trial's input and OpenCV seed. Its timing covers the pose estimator and gate, excluding image capture, decoding and optical flow.

## RSI iteration loop

Run the gates against the checked-in fixture and compare OpenCV thread counts on an actual sequence. The loop warms up each profile, alternates run order, checks pose and rejection equivalence, hashes the input data and records median and P95 wall time for the entire replay. Use the same machine, sequence and dependency versions to compare revisions.

```powershell
python -m pip install -r requirements-ci.txt
python rsi_loop.py --report rsi-ci.json
python rsi_loop.py --sequence gemini336l-test-054604 --reference-sequence synthetic --report rsi-hardware.json
python rgbd_detect.py path/to/yolo26n.onnx gemini336l-test-054604/000.jpg gemini336l-test-054604/000.npy
```

1. Record a baseline. Keep real frames and ground truth outside version control. For localization collect measured straight, return and turning routes, stationary clips, dynamic foreground, low light and deliberate occlusion. Use independent trajectory ground truth for absolute error, and keep separate tuning and acceptance inputs.
2. Change one parameter or algorithm at a time. Compare tracking availability, resets, translation and rotation error, full replay latency and per-stage latency. For recognition use labeled RGB frames and known ranges to measure precision, recall and distance error. The current detector test covers class-aware suppression and missing depth. The reported central-box median is an optical-axis depth estimate and can include background.
3. Run the synthetic and stress gates on every change. Use `--max-replay-p95-ms` on a fixed runner and calibrated fixture when a latency budget is available. Apply any thread setting using `--threads` after verifying repeatable improvement on the target board. Confirm results on an independent hardware run before changing defaults.
4. GitHub Actions verifies Windows and Linux and stores reports. Version tags produce a checksummed offline source bundle after both jobs pass. On the X5, use the specific camera/firmware and target Python/OpenCV runtime to validate capture, synchronization, performance and reconnect behavior before promoting a build. The current artifact contains the offline pipeline and fixtures and requires independent hardware acceptance before any robot integration.

The known-pose gate uses 2 mm and 2 mrad equivalence tolerances against the committed synthetic baseline. The stress run also checks availability in clean conditions and counts accepted translation errors above 5 cm. In the current fixture, dominant coherent foreground at 85% of matches can still produce incorrect accepted poses. A common depth-scale bias requires independent range or motion evidence to detect. Real captured frames without independent ground truth provide tracking and performance evidence only.

### YOLO26 detection and MAGSAC pose estimation

Export a 640-pixel, batch-one end-to-end YOLO26 detection model with Ultralytics. The detector reverses letterboxing before measuring depth on the color grid. The end-to-end export uses six values per detection and supplies its own filtered boxes. The previous YOLOv5 model uses the explicit `--format yolov5` option.

```powershell
yolo export model=yolo26n.pt format=onnx imgsz=640 batch=1
python rgbd_detect.py yolo26n.onnx gemini336l-test-054604/000.jpg gemini336l-test-054604/000.npy
python rgbd_odometry.py --sequence gemini336l-test-054604 --solver magsac --motion-gate --output poses-magsac.csv
```

The optional USAC solver scores PnP hypotheses with MAGSAC. It shares the existing inlier, geometry, pose refinement and motion checks. The RSI stress suite runs both solvers on the same known-motion fixtures and reports tracking availability, translation error and compute P95. Use measured trajectory error and latency on the target board to decide whether to promote the candidate.

For sparse registered depth, `--depth-features` restricts feature selection to the interior of valid depth regions. Run paired replays to check availability, pose segments and measured trajectory error before using the option on a robot.

```powershell
python rgbd_odometry.py --sequence straight --motion-gate --output straight-baseline.csv
python rgbd_odometry.py --sequence straight --motion-gate --depth-features --output straight-depth-features.csv
```
