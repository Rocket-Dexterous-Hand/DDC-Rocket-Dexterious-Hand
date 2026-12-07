"""Stress RGB-D PnP with clustered depth, planar geometry, and coherent motion."""
import csv
from pathlib import Path
import sys
from time import perf_counter_ns
import cv2
import numpy as np
from rgbd_odometry import estimate
from motion_gate import check_motion_support


def main(output):
    cv2.setNumThreads(4)
    k = np.array([[420.,0,320],[0,420,240],[0,0,1]])
    pixels = np.float64([(x,y) for y in range(60,441,38) for x in range(65,596,38)])
    x,y = pixels.astype(int).T
    rays = np.column_stack((pixels,np.ones(len(pixels)))) @ np.linalg.inv(k).T
    rows = []
    for seed in range(60):
        rng = np.random.default_rng(12113+seed)
        z = rng.uniform(1.5,5,len(pixels))
        noise = rng.normal(0,.35,pixels.shape)
        order = rng.permutation(len(pixels))
        truth = np.array([-.12,.02,.03])
        r = np.array([.01,-.035,.02])
        for scenario in ('diverse', 'far_plane', 'clustered_depth', 'two_depth_layers',
                         'moving_30pct', 'moving_45pct', 'moving_65pct', 'moving_85pct', 'scale_bias'):
            values = z.copy()
            if scenario == 'far_plane':
                values[:] = 6
            if scenario == 'two_depth_layers':
                values = np.where(x<320,2.,4.)
            xyz = rays*values[:,None]
            observed = cv2.projectPoints(xyz,r,truth,k,None)[0].reshape(-1,2) + noise
            if scenario.startswith('moving_'):
                fraction = int(scenario.split('_')[1][:-3]) / 100
                selection = order[:int(fraction*len(order))]
                observed[selection] = cv2.projectPoints(xyz[selection],r,truth+[-.15,.08,0],k,None)[0].reshape(-1,2) + noise[selection]
            if scenario == 'clustered_depth':
                values[(x<255)|(x>385)|(y<190)|(y>300)] = np.nan
            values += rng.normal(0,.025,len(values))
            if scenario == 'scale_bias':
                values *= 1.2
            depth = np.full((480,640),np.nan,np.float32)
            depth[y,x] = values
            variants = (('base', None, 'epnp'), ('gated', check_motion_support, 'epnp'),
                        ('magsac', check_motion_support, 'magsac'))
            if seed % 2:
                variants = variants[::-1]
            for name, gate, solver in variants:
                cv2.setRNGSeed(seed+840)
                diagnostics = {}
                start = perf_counter_ns()
                result, _, inliers, reprojection = estimate(
                    pixels, observed, depth, k, motion_gate=gate, diagnostics=diagnostics, solver=solver)
                elapsed_ms = (perf_counter_ns() - start) / 1e6
                error = (np.linalg.norm(result[:3,3]-truth)*100) if result is not None else None
                rows.append((scenario,seed,name,int(result is not None),error,inliers,
                             reprojection,diagnostics.get('rejection',''),elapsed_ms))
    with Path(output).open('x',newline='',encoding='utf-8') as f:
        writer=csv.writer(f)
        writer.writerow(('scenario','seed','variant','valid','translation_error_cm','inliers',
                         'reprojection_px','rejection','elapsed_ms'))
        writer.writerows(rows)
    for scenario in dict.fromkeys(row[0] for row in rows):
        for variant in ('base','gated','magsac'):
            group=[r for r in rows if r[0]==scenario and r[2]==variant]
            valid=[r for r in group if r[3]]
            print(f'{scenario} {variant}: accepted={len(valid)}/60; accepted errors >5cm={sum(r[4]>5 for r in valid)}',end='')
            if valid:
                print(f'; translation P95={np.percentile([r[4] for r in valid],95):.2f} cm',end='')
            print(f'; compute P95={np.percentile([r[8] for r in group],95):.2f} ms')



if __name__ == '__main__':
    main(sys.argv[1])
