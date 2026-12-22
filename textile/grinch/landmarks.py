"""CPU inference for the 2023 OpenCV Zoo palm and hand-pose ONNX models.

Model layouts and crop conventions follow the OpenCV Zoo reference demos:
https://github.com/opencv/opencv_zoo/tree/main/models/palm_detection_mediapipe
https://github.com/opencv/opencv_zoo/tree/main/models/handpose_estimation_mediapipe
"""
from pathlib import Path

import cv2 as cv
import numpy as np


def _anchors(stride, repeats):
    """Generate row-major SSD cell centres in the 192-pixel input space."""
    centres = np.arange(stride/2, 192, stride, dtype=np.float32)
    grid = np.stack(np.meshgrid(centres, centres), axis=-1).reshape(-1, 2)
    return np.repeat(grid, repeats, axis=0)


ANCHORS = np.concatenate((_anchors(8, 2), _anchors(16, 6)))


def _load(path):
    """Load a local ONNX file using OpenCV's CPU backend."""
    try:
        model = cv.dnn.readNetFromONNX(str(path))
        model.setPreferableBackend(cv.dnn.DNN_BACKEND_OPENCV)
        # The OpenCV 5 graph engine runs on CPU and has no target selector.
        if cv.getVersionMajor() < 5:
            model.setPreferableTarget(cv.dnn.DNN_TARGET_CPU)
        return model
    except cv.error as exc:
        raise RuntimeError("Cannot load the local Grinch hand models.") from exc


def _run(model, rgb):
    """Both models expect RGB floats with the colour channel last."""
    model.setInput(rgb[None].astype(np.float32)/255)
    return model.forward(model.getUnconnectedOutLayersNames())


def _transform(palm):
    """Rotate wrist-to-middle-knuckle upright, then frame the extended fingers."""
    dx, dy = palm[2]-palm[0]
    if np.hypot(dx, dy) < 2:
        return None
    rotation = cv.getRotationMatrix2D((0, 0), np.degrees(np.arctan2(dx, -dy)), 1)[:, :2]
    upright = palm @ rotation.T
    extent = np.ptp(upright, axis=0)
    centre = upright.min(axis=0) + extent/2
    # Shift up by 40% of palm height and scale a three-palm square to 224 px.
    centre[1] -= .4*extent[1]
    scale = 224/(3*max(extent))
    return np.column_stack((rotation*scale, 112-centre*scale))


class HandModels:
    """Decode one palm first. Skip pose inference for empty or crowded frames."""
    def __init__(self, directory):
        root = Path(directory)
        self.palm = _load(root/"palm_detection_mediapipe_2023feb.onnx")
        self.hand = _load(root/"handpose_estimation_mediapipe_2023feb.onnx")

    def palms(self, image):
        """Remove duplicate palm boxes and undo letterboxing of seven keypoints."""
        scale = 192/max(image.size)
        size = np.maximum(1, np.round(np.array(image.size)*scale)).astype(int)
        left, top = (192-size)//2
        rgb = np.zeros((192, 192, 3), dtype=np.uint8)
        rgb[top:top+size[1], left:left+size[0]] = cv.resize(np.asarray(image), tuple(size))
        offsets, logits = _run(self.palm, rgb)
        scores = 1/(1+np.exp(-np.clip(logits.ravel(), -80, 80)))
        keep = (scores >= .65) & np.isfinite(offsets[0]).all(axis=1)
        if not keep.any():
            return []
        anchors, values = ANCHORS[keep], offsets[0, keep]
        # NMSBoxes expects top-left x/y followed by width and height.
        boxes = values[:, :4].copy()
        boxes[:, :2] += anchors - boxes[:, 2:]/2
        selected = cv.dnn.NMSBoxes(boxes.tolist(), scores[keep].tolist(), .65, .3)
        return [(values[i, 4:].reshape(7, 2)+anchors[i]-(left, top))/scale for i in selected]

    def pose(self, image, palm):
        """Map the overlay back to the source. 3D lengths are rotation invariant."""
        transform = _transform(palm)
        if transform is None:
            return None
        crop = cv.warpAffine(np.asarray(image), transform, (224, 224))
        screen, presence, right, world = _run(self.hand, crop)
        if not .8 <= presence.item() <= 1:
            return None
        inverse = cv.invertAffineTransform(transform)
        pixels = screen.reshape(21, 3)[:, :2] @ inverse[:, :2].T + inverse[:, 2]
        points = tuple(map(tuple, (pixels/image.size).tolist()))
        return points, world.reshape(21, 3).tolist(), right.item()
