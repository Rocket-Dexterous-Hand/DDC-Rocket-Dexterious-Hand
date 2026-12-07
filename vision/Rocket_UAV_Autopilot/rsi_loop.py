"""Compare RGB-D replay candidates and enforce deterministic correctness checks."""
import argparse
import csv
import hashlib
import json
import platform
import tempfile
from pathlib import Path
from time import perf_counter

import cv2
import numpy as np

from depth_gate_bench import main as stress
from motion_gate import check_motion_support
from rgbd_detect import self_test as detection_self_test
from rgbd_odometry import replay, self_test

ROOT = Path(__file__).resolve().parent
POSE = ('x_m', 'y_m', 'z_m', 'rx_rad', 'ry_rad', 'rz_rad')


def read_rows(path):
    with path.open(newline='', encoding='utf-8') as handle:
        return list(csv.DictReader(handle))


def assert_equivalent(reference, candidate):
    if len(reference) != len(candidate):
        raise ValueError('Replay frame count changed')
    state = ('timestamp_s', 'segment', 'pose_valid', 'rejection')
    for index, (expected, actual) in enumerate(zip(reference, candidate)):
        if any(expected[key] != actual[key] for key in state):
            raise ValueError(f'Frame {index}: tracking state changed')
        if actual['pose_valid'] == '0':
            if any(actual[key] for key in POSE):
                raise ValueError(f'Frame {index}: invalid pose leaked')
            continue
        difference = np.array([float(expected[key]) - float(actual[key]) for key in POSE])
        if not np.isfinite(difference).all() or np.linalg.norm(difference[:3]) > .002 or np.linalg.norm(difference[3:]) > .002:
            raise ValueError(f'Frame {index}: pose differs by more than 2 mm or 2 mrad')


def benchmark(sequence, work, repeats):
    timings = {1: [], 2: [], 4: []}
    outputs = {}
    for run in range(repeats + 1):
        order = (4, 2, 1) if run % 2 else (1, 2, 4)
        for threads in order:
            cv2.setRNGSeed(42)
            path = work / f'{run}-{threads}.csv'
            start = perf_counter()
            replay(sequence, path, check_motion_support, threads=threads)
            elapsed = (perf_counter() - start) * 1000
            rows = read_rows(path)
            if threads in outputs:
                assert_equivalent(outputs[threads], rows)
            outputs[threads] = rows
            if run:
                timings[threads].append(elapsed)
    baseline = outputs[4]
    if len(baseline) < 2 or not any(row['pose_valid'] == '1' for row in baseline):
        raise ValueError('Sequence produced no valid motion estimates')
    for rows in outputs.values():
        assert_equivalent(baseline, rows)
    if sequence.resolve() == (ROOT / 'synthetic').resolve():
        golden = read_rows(ROOT / 'synthetic-poses-gated.csv')
        assert_equivalent(golden, baseline)
        masked = work / 'depth-features.csv'
        cv2.setRNGSeed(42)
        replay(sequence, masked, check_motion_support, depth_features=True)
        assert_equivalent(golden, read_rows(masked))
    manifest_path = sequence / 'sequence.json'
    manifest_bytes = manifest_path.read_bytes()
    digest = hashlib.sha256(manifest_bytes)
    frames = json.loads(manifest_bytes)['frames']
    for name in sorted({frame[key] for frame in frames for key in ('image', 'depth')}):
        digest.update(hashlib.sha256((sequence / name).read_bytes()).digest())
    return {
        'sequence': str(sequence),
        'input_sha256': digest.hexdigest(),
        'valid_transitions': sum(row['pose_valid'] == '1' for row in baseline),
        'transitions': len(baseline) - 1,
        'segments': int(baseline[-1]['segment']),
        'replay_ms': {
            str(n): {'median': float(np.median(t)), 'p95': float(np.percentile(t, 95))}
            for n, t in timings.items()
        },
    }


def check_stress(work):
    path = work / 'stress.csv'
    stress(path)
    rows = read_rows(path)
    groups = {}
    for row in rows:
        groups.setdefault((row['scenario'], row['variant']), []).append(row)
    summary = {}
    for (scenario, variant), group in groups.items():
        errors = [float(row['translation_error_cm']) for row in group if row['valid'] == '1']
        if not np.isfinite(errors).all():
            raise ValueError(f'{scenario}/{variant}: nonfinite pose error')
        summary[f'{scenario}/{variant}'] = {
            'accepted': len(errors), 'trials': len(group),
            'accepted_over_5cm': sum(error > 5 for error in errors),
            'translation_p95_cm': float(np.percentile(errors, 95)) if errors else None,
            'compute_p95_ms': float(np.percentile([float(row['elapsed_ms']) for row in group], 95)),
        }
    for variant in ('gated', 'magsac'):
        clean = summary[f'diverse/{variant}']
        if clean['accepted'] < .95 * clean['trials'] or clean['translation_p95_cm'] > .5:
            raise ValueError(f'{variant}: clean geometry failed the accuracy or availability gate')
        moderate = summary[f'moving_30pct/{variant}']
        if moderate['accepted'] < .95 * moderate['trials'] or moderate['accepted_over_5cm']:
            raise ValueError(f'{variant}: moderate foreground motion failed the tracking gate')
        for scenario in ('moving_45pct', 'moving_65pct'):
            if summary[f'{scenario}/{variant}']['accepted_over_5cm']:
                raise ValueError(f'{scenario}/{variant}: accepted a pose with over 5 cm error')
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sequence', type=Path, default=ROOT / 'synthetic')
    parser.add_argument('--reference-sequence', type=Path)
    parser.add_argument('--max-replay-p95-ms', type=float,
                        help='Optional four-thread replay budget for a fixed runner and dataset')
    parser.add_argument('--repeats', type=int, default=5)
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    if args.repeats < 2:
        parser.error('--repeats must be at least 2')
    self_test()
    detection_self_test()
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        report = {
            'system': platform.platform(),
            'opencv': cv2.__version__,
            'numpy': np.__version__,
            'detection_postprocessing': 'passed',
            'replay': benchmark(args.sequence, work, args.repeats),
            'stress': check_stress(work),
        }
        if args.reference_sequence:
            reference_work = work / 'reference'
            reference_work.mkdir()
            report['reference_replay'] = benchmark(args.reference_sequence, reference_work, args.repeats)
    args.report.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    if args.max_replay_p95_ms is not None and not (
        report['replay']['replay_ms']['4']['p95'] <= args.max_replay_p95_ms
    ):
        raise SystemExit('Four-thread replay exceeded its P95 latency budget')


if __name__ == '__main__':
    main()
