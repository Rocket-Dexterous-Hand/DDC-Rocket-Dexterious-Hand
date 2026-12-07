"""Offline candidate for detecting a competing rigid-motion explanation."""
import cv2
import numpy as np


def check_motion_support(points, image, intrinsics, primary, residual_limit=2.0):
    projection, _ = cv2.projectPoints(
        points, cv2.Rodrigues(primary[:3, :3])[0], primary[:3, 3], intrinsics, None
    )
    residual = np.linalg.norm(projection.reshape(-1, 2) - image, axis=1)
    supports_primary = residual <= residual_limit
    support = int(supports_primary.sum())
    if support < 12 or support / len(points) < 0.60:
        return "low_primary_support"

    remaining = ~supports_primary
    rival_min = max(16, int(np.ceil(0.45 * support)))
    if remaining.sum() < rival_min:
        return None
    ok, _, _, inliers = cv2.solvePnPRansac(
        np.ascontiguousarray(points[remaining]), np.ascontiguousarray(image[remaining]),
        intrinsics, None, iterationsCount=100, reprojectionError=residual_limit,
        confidence=0.99, flags=cv2.SOLVEPNP_EPNP,
    )
    if ok and inliers is not None and len(inliers) >= rival_min:
        return "competing_rigid_motion"
    return None
