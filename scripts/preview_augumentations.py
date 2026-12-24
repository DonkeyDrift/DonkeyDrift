#!/usr/bin/env python3
"""
Usage:
    python scripts/preview_augumentations.py [--config config.py] [--camera 0]
    python scripts/preview_augumentations.py [--config config.py] --image path/to/img.jpg

Note:
    This script previews augmentations used when the model is being trained.
    Supported augmentations come from ImageAugmentation (BRIGHTNESS / BLUR).
"""
import argparse
import time

import cv2

from donkeycar.config import Config
from donkeycar.pipeline.augmentations import ImageAugmentation

# Camera Parameters
WIDTH = 640
HEIGHT = 480

DEFAULT_PREVIEW_AUGMENTATIONS = ['BRIGHTNESS', 'BLUR']


def load_cfg(config_path=None):
    cfg = Config()
    if config_path:
        cfg.from_pyfile(config_path)
    return cfg


def build_augmentation(cfg, prob=1.0):
    if not getattr(cfg, 'AUGMENTATIONS', None):
        cfg.AUGMENTATIONS = list(DEFAULT_PREVIEW_AUGMENTATIONS)
    return ImageAugmentation(cfg, 'AUGMENTATIONS', prob=prob)


def preview_augmentations(cfg=None, camera_index=0, image_path=None):
    if cfg is None:
        cfg = load_cfg()
    aug = build_augmentation(cfg, prob=1.0)

    if image_path is not None:
        frame = cv2.imread(image_path)
        if frame is None:
            raise FileNotFoundError(f"Unable to read image: {image_path}")
        try:
            cv2.imshow('Original', frame)
            cv2.imshow('Augmented', aug.run(frame))
            cv2.waitKey(0)
        finally:
            cv2.destroyAllWindows()
        return

    print('Connecting to Camera')
    capture = cv2.VideoCapture(camera_index)
    try:
        time.sleep(2)
        if capture.isOpened():
            print('Camera Connected.')
        else:
            print('Unable to connect. Are you sure you are using the right camera parameters ?')
            return

        while True:
            success, frame = capture.read()
            if success:
                cv2.imshow('Original', frame)
                cv2.imshow('Augmented', aug.run(frame))
                prompt = cv2.waitKey(1) & 0xFF
                if prompt == ord('q'):
                    break
    finally:
        capture.release()
        cv2.destroyAllWindows()


def main():
    parser = argparse.ArgumentParser(
        description="Preview training image augmentations (BRIGHTNESS / BLUR)")
    parser.add_argument('--config', default=None,
                        help='Path to config.py (default: built-in preview augmentation set)')
    parser.add_argument('--camera', type=int, default=0,
                        help='Camera device index when previewing live (default: 0)')
    parser.add_argument('--image', default=None,
                        help='Preview on a single image file instead of opening a camera')
    args = parser.parse_args()
    preview_augmentations(load_cfg(args.config),
                          camera_index=args.camera,
                          image_path=args.image)


if __name__ == "__main__":
    main()
