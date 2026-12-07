"""YOLO26 and YOLOv5 ONNX detection on registered RGB-D frames."""
import argparse
import json
from pathlib import Path
from time import perf_counter

import cv2
import numpy as np


def box_result(cls, score, box, depth_m):
    left, top, w, h = box
    dx, dy = w // 4, h // 4
    patch = depth_m[top + dy:top + h - dy, left + dx:left + w - dx]
    valid = patch[np.isfinite(patch) & (patch >= .15) & (patch <= 12.)]
    return {
        'class_id': int(cls), 'confidence': float(score),
        'box_xywh': box.tolist(),
        'range_m': float(np.median(valid)) if len(valid) >= max(9, .2 * patch.size) else None,
    }


def letterbox(image):
    height, width = image.shape[:2]
    scale = 640 / max(height, width)
    size = (max(1, round(width * scale)), max(1, round(height * scale)))
    left, top = (640 - size[0]) // 2, (640 - size[1]) // 2
    canvas = np.full((640, 640, 3), 114, np.uint8)
    canvas[top:top + size[1], left:left + size[0]] = cv2.resize(image, size)
    return canvas, (left, top, size[0] / width, size[1] / height)


def yolo26_detections(predictions, depth_m, geometry, confidence=.25):
    if predictions.ndim != 2 or predictions.shape[1] != 6:
        raise ValueError('Expected YOLO26 end-to-end rows [x1, y1, x2, y2, confidence, class]')
    height, width = depth_m.shape
    left, top, sx, sy = geometry
    rows = predictions[np.isfinite(predictions).all(axis=1) & (predictions[:, 4] >= confidence)
                       & (predictions[:, 5] >= 0) & (predictions[:, 5] == np.floor(predictions[:, 5]))]
    corners = np.clip(np.rint((rows[:, :4] - [left, top, left, top]) / [sx, sy, sx, sy]),
                      0, [width, height, width, height]).astype(int)
    result = [box_result(cls, score, np.r_[xy1, xy2 - xy1], depth_m)
              for (score, cls), (xy1, xy2) in zip(rows[:, 4:], corners.reshape(-1, 2, 2))
              if (xy2 > xy1).all()]
    return sorted(result, key=lambda item: item['confidence'], reverse=True)


def detections(predictions, depth_m, *, confidence=.25, iou=.45):
    if predictions.ndim != 2 or predictions.shape[1] < 6:
        raise ValueError('Expected YOLOv5 output rows with box, objectness and class scores')
    height, width = depth_m.shape
    predictions = predictions[np.isfinite(predictions).all(axis=1)]
    if not len(predictions):
        return []
    classes = predictions[:, 5:].argmax(axis=1)
    scores = predictions[:, 4] * predictions[np.arange(len(predictions)), classes + 5]
    keep = (scores >= confidence) & (predictions[:, 2:4] > 0).all(axis=1)
    x, y, w, h = predictions[keep, :4].T
    classes, scores = classes[keep], scores[keep]
    corners = np.column_stack((x - w / 2, y - h / 2, x + w / 2, y + h / 2))
    corners = np.clip(np.rint(corners * [width / 640, height / 640, width / 640, height / 640]),
                      0, [width, height, width, height]).astype(int)
    boxes = np.column_stack((corners[:, :2], corners[:, 2:] - corners[:, :2]))
    result = []
    for cls in np.unique(classes):
        indices = np.flatnonzero((classes == cls) & (boxes[:, 2:] > 0).all(axis=1))
        if not len(indices):
            continue
        retained = cv2.dnn.NMSBoxes(boxes[indices].tolist(), scores[indices].tolist(), 0., iou)
        for index in indices[np.asarray(retained, dtype=int).reshape(-1)]:
            result.append(box_result(cls, scores[index], boxes[index], depth_m))
    return sorted(result, key=lambda item: item['confidence'], reverse=True)


def self_test():
    depth = np.full((480, 640), np.nan, dtype=np.float32)
    depth[190:290, 270:370] = 2
    rows = np.array([[320, 320, 180, 180, .9, .9, .1],
                     [320, 320, 180, 180, .8, .9, .1],
                     [320, 320, 180, 180, .8, .1, .9],
                     [100, 100, 60, 60, .7, .9, .1],
                     [np.nan, 100, 60, 60, .7, .9, .1]])
    result = detections(rows, depth)
    assert [item['class_id'] for item in result] == [0, 1, 0]
    assert [item['range_m'] for item in result] == [2., 2., None]
    assert detections(rows, np.zeros_like(depth))[0]['range_m'] is None
    assert detections(rows[:0], depth) == []
    _, geometry = letterbox(np.zeros((480, 640, 3), np.uint8))
    result = yolo26_detections(np.array([[270, 270, 370, 370, .9, 2],
                                         [0, 0, 100, 60, .8, 1]]), depth, geometry)
    assert len(result) == 1 and result[0]['box_xywh'] == [270, 190, 100, 100]
    assert result[0]['range_m'] == 2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('model', type=Path)
    parser.add_argument('image', type=Path)
    parser.add_argument('depth', type=Path)
    parser.add_argument('--format', choices=('yolo26', 'yolov5'), default='yolo26')
    parser.add_argument('--backend', choices=('opencv', 'onnxruntime'), default='opencv')
    args = parser.parse_args()
    image = cv2.imread(str(args.image))
    depth = np.load(args.depth, allow_pickle=False)
    if image is None or image.shape[:2] != depth.shape:
        parser.error('Expected aligned color and depth with matching dimensions')
    if args.backend == 'onnxruntime':
        import onnxruntime as ort

        options = ort.SessionOptions()
        options.intra_op_num_threads = 4
        model = ort.InferenceSession(str(args.model), sess_options=options,
                                     providers=['CPUExecutionProvider'])
        input_name = model.get_inputs()[0].name
    else:
        model = cv2.dnn.readNetFromONNX(str(args.model))
    start = perf_counter()
    if args.format == 'yolo26':
        image, geometry = letterbox(image)
    blob = cv2.dnn.blobFromImage(image, 1 / 255, (640, 640), swapRB=True)
    if args.backend == 'onnxruntime':
        output = model.run(None, {input_name: blob})[0]
    else:
        model.setInput(blob)
        output = model.forward()
    if args.format == 'yolo26':
        result = yolo26_detections(output[0], depth, geometry)
    else:
        result = detections(output[0], depth)
    print(json.dumps({'processing_ms': (perf_counter() - start) * 1000, 'detections': result}))


if __name__ == '__main__':
    main()

