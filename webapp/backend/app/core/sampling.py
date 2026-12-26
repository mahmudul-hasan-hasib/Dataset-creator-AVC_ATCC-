from __future__ import annotations
from typing import Dict, Iterable

import cv2
import numpy as np


def laplacian_blur_score(frame_bgr) -> float:
    gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
    # 16-bit holds every possible value exactly, at a quarter of the memory of 64-bit floats
    return float(cv2.meanStdDev(cv2.Laplacian(gray, cv2.CV_16S))[1][0, 0] ** 2)


def dhash(frame_bgr, hash_size: int = 8) -> int:
    # difference hash
    gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
    resized = cv2.resize(gray, (hash_size + 1, hash_size), interpolation=cv2.INTER_AREA)
    diff = resized[:, 1:] > resized[:, :-1]
    # convert to int bitmask
    v = 0
    for bit in diff.flatten():
        v = (v << 1) | int(bool(bit))
    return int(v)


def phash(frame_bgr, hash_size: int = 8, highfreq_factor: int = 4) -> int:
    # simple pHash via DCT
    gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
    img_size = hash_size * highfreq_factor
    resized = cv2.resize(gray, (img_size, img_size), interpolation=cv2.INTER_AREA)
    f = np.float32(resized)
    dct = cv2.dct(f)
    dct_low = dct[:hash_size, :hash_size]
    # exclude DC term for robustness
    med = np.median(dct_low[1:, 1:])
    bits = dct_low > med
    v = 0
    for bit in bits.flatten():
        v = (v << 1) | int(bool(bit))
    return int(v)


def hamming_distance(a: int, b: int) -> int:
    return int((int(a) ^ int(b)).bit_count())


def combined_hash(frame_bgr) -> Dict[str, int]:
    return {"dhash": dhash(frame_bgr), "phash": phash(frame_bgr)}


def is_near_duplicate(candidate: Dict[str, int], recent: Iterable[Dict[str, int]], max_distance: int = 5) -> bool:
    """True if dHash or pHash differs from any recent hash by at most ``max_distance`` of 64 bits."""
    return any(
        hamming_distance(candidate[key], other[key]) <= max_distance
        for other in recent
        for key in ("dhash", "phash")
    )
