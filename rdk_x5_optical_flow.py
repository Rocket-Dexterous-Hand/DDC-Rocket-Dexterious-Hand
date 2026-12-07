import argparse
from time import perf_counter
import cv2
import numpy as np


def track(old, new):
    points = cv2.goodFeaturesToTrack(old, 150, 0.015, 8)
    if points is None:
        return 0, 0
    moved, status, _ = cv2.calcOpticalFlowPyrLK(old, new, points, None)
    if moved is None or not status.any():
        return 0, len(points)
    valid = status.ravel().astype(bool)
    back, status, _ = cv2.calcOpticalFlowPyrLK(new, old, moved[valid], None)
    if back is None:
        return 0, len(points)
    error = np.linalg.norm((back - points[valid]).reshape(-1, 2), axis=1)
    return int(np.count_nonzero(status.ravel().astype(bool) & (error < 1))), len(points)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--device', default='/dev/video0')
    parser.add_argument('--frames', type=int, default=120)
    args = parser.parse_args()
    if args.frames < 1:
        parser.error('--frames must be positive')
    cv2.setNumThreads(2)
    cap = cv2.VideoCapture(args.device, cv2.CAP_V4L2)
    results = []
    previous = None
    try:
        if not cap.isOpened():
            raise RuntimeError(f'Cannot open {args.device}')
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*'MJPG'))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        cap.set(cv2.CAP_PROP_FPS, 30)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        print(f'Camera: {cap.get(cv2.CAP_PROP_FRAME_WIDTH):g}x{cap.get(cv2.CAP_PROP_FRAME_HEIGHT):g} @ {cap.get(cv2.CAP_PROP_FPS):g} fps')
        for index in range(args.frames + 16):
            start = perf_counter()
            ok, frame = cap.read()
            captured = perf_counter()
            if not ok:
                raise RuntimeError(f'Frame {index} could not be read')
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            if previous is not None:
                tracked, detected = track(previous, gray)
                end = perf_counter()
                if index >= 16:
                    results.append((captured-start, end-captured, end-start, tracked, detected))
            previous = gray
    finally:
        cap.release()
    data = np.asarray(results)
    for label, elapsed in zip(('capture/decode', 'optical flow', 'read to result'), data[:, :3].T * 1000):
        print(f'{label}: mean={elapsed.mean():.2f} ms P95={np.percentile(elapsed, 95):.2f} ms')
    tracked, detected = data[:, 3:].T
    print(f'{len(results)} pairs, median tracked={np.median(tracked):.0f}, retention={tracked.sum()/max(detected.sum(),1):.1%}')


if __name__ == '__main__':
    main()
