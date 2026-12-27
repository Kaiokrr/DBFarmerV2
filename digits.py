"""
DBFarmer - reads a number on the screen, such as the Chrono Crystals counter.
Works without any OCR program: digits.npz holds a small model made by tools/train_digits.py.
It would rather answer "not sure" than give a wrong number.
https://github.com/Kaiokrr/DBFarmerV2
"""

from __future__ import annotations

import os
from collections import defaultdict, namedtuple

import cv2
import numpy as np

from common import APP_DIR

MODEL_PATH = os.path.join(APP_DIR, "digits.npz")

Reading = namedtuple("Reading", "value sure")      # value: int or None, sure: 0 to 1
NOTHING = Reading(None, 0.0)

WORK_H = 96         # the area is enlarged to this height before looking at it
OTHER  = 10         # class of everything that is not a digit
SURE   = 0.80       # below this, the number must not be shown as a fact

_model = None


def _strokes(box) -> np.ndarray:
    """How much of each direction (8 of them) the lines take in each part (4 x 4) of the shape."""
    img = box.astype(np.float32) / 255
    gx, gy = np.zeros_like(img), np.zeros_like(img)
    gx[:, 1:-1], gy[1:-1] = img[:, 2:] - img[:, :-2], img[2:] - img[:-2]
    size = np.hypot(gx, gy)
    turn = (np.arctan2(gy, gx) / (2 * np.pi) * 8) % 8
    low = np.floor(turn).astype(int) % 8
    part = turn - np.floor(turn)
    planes = np.zeros((8, 28, 28), np.float32)
    ys, xs = np.indices((28, 28))
    planes[low, ys, xs] = size * (1 - part)
    planes[(low + 1) % 8, ys, xs] += size * part
    cells = planes.reshape(8, 4, 7, 4, 7).sum(axis=(2, 4))
    return (cells / (np.sqrt((cells ** 2).sum()) + 1e-3)).ravel()


def features(glyphs) -> np.ndarray:
    """One row per glyph. A glyph is a float mask from 0 to 1, cut to its edges."""
    rows = []
    for g in glyphs:
        h, w = g.shape[:2]
        k = 24 / max(h, w)
        size = (max(1, round(w * k)), max(1, round(h * k)))
        small = cv2.resize(g.astype(np.float32), size, interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_LINEAR)
        box = np.zeros((28, 28), np.uint8)
        y, x = (28 - size[1]) // 2, (28 - size[0]) // 2
        box[y:y + size[1], x:x + size[0]] = np.clip(small * 255, 0, 255)
        thumb = cv2.resize(box, (14, 14), interpolation=cv2.INTER_AREA).ravel() / 255
        rows.append(np.concatenate([_strokes(box) * 4, thumb, [w / h]]))
    return np.asarray(rows, np.float32)


def classify(glyphs) -> np.ndarray:
    """Probability of each class (0 to 9, then "not a digit") for each glyph."""
    global _model
    if _model is None:
        with np.load(MODEL_PATH) as f:
            _model = [f[k].astype(np.float32) for k in ("mean", "std", "w1", "b1", "w2", "b2")]
    mean, std, w1, b1, w2, b2 = _model
    x = np.maximum(0, (features(glyphs) - mean) / std @ w1 + b1) @ w2 + b2
    x = np.exp(x - x.max(axis=1, keepdims=True))
    return x / x.sum(axis=1, keepdims=True)


def _masks(gray):
    """
    Black and white versions of the area, as we do not know the color of the text:
    (light text or not, picture). For each kind, the first one keeps the most ink.
    """
    low, high = np.percentile(gray, (2, 99))
    if high - low < 30:
        return
    otsu, _ = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    for level in sorted({int(otsu), *(int(low + (high - low) * p) for p in (0.45, 0.58, 0.70, 0.80, 0.88))}):
        yield True, gray > level
    for level in sorted((int(otsu), int(low + (high - low) * 0.30)), reverse=True):
        yield False, gray <= level


def _beside(stats, top, tall, start, end) -> bool:
    """Is there anything as tall as a digit right next to the number? Commas and dots do not count."""
    for x, y, w, h, area in stats[1:]:
        inside = min(y + h, top + tall) - max(y, top)
        if inside > 0.45 * tall and area > 0.015 * tall * tall \
                and (x + w > end + 0.1 * tall and x < end + 0.5 * tall or x < start - 0.1 * tall and x + w > start - 0.5 * tall):
            return True
    return False


def _line(mask):
    """
    Shapes that stand in a row like the digits of a number: [(x, y, w, h, shape), ...], and the
    [x0, x1] of the other shapes at the same height: two digits that touch, an icon...
    """
    H, W = mask.shape
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=4)
    shapes, others = [], []
    for i in range(1, count):
        x, y, w, h, area = stats[i]
        if h >= 0.30 * H and w <= 1.25 * h and area >= 0.06 * w * h and h < 0.99 * H:
            shapes.append((x, y, w, h, i))
    best = []
    for _, y0, _, h0, _ in shapes:       # the largest group with the same height and the same base line
        row = [s for s in shapes if abs(s[3] - h0) <= 0.14 * h0 and abs(s[1] - y0) <= 0.14 * h0]
        if len(row) > len(best):
            best = row
    best.sort()
    if best:
        top, tall = np.median([s[1] for s in best]), np.median([s[3] for s in best])
        used = {s[4] for s in best}
        for i in range(1, count):
            x, y, w, h, area = stats[i]
            inside = min(y + h, top + tall) - max(y, top)       # commas and dots are much shorter
            if i not in used and inside > 0.45 * tall and area > 0.015 * tall * tall:
                others.append((x, x + w))
    return [(x, y, w, h, (labels[y:y + h, x:x + w] == i).astype(np.float32)) for x, y, w, h, i in best], others


def read_number(bgr) -> Reading:
    """The number written in a small picture."""
    if bgr is None or min(bgr.shape[:2]) < 8:
        return NOTHING
    k = WORK_H / bgr.shape[0]
    big = cv2.resize(bgr, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC if k > 1 else cv2.INTER_AREA)
    votes, best = defaultdict(float), {}
    for channel in (cv2.cvtColor(big, cv2.COLOR_BGR2GRAY), big.max(axis=2), big.min(axis=2)):
        most_ink = {}
        for light, mask in _masks(channel):
            if light not in most_ink:
                most_ink[light] = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=4)[2]
            row, others = _line(mask)
            if not 1 <= len(row) <= 9:
                continue
            p = classify([s[4] for s in row])
            kind = p.argmax(axis=1)
            # An icon caught at one end of the area is not part of the number
            while len(row) > 1 and kind[0] == OTHER:
                row, p, kind = row[1:], p[1:], kind[1:]
            while len(row) > 1 and kind[-1] == OTHER:
                row, p, kind = row[:-1], p[:-1], kind[:-1]
            if OTHER in kind:
                continue
            tall = np.median([s[3] for s in row])
            start, end = row[0][0], row[-1][0] + row[-1][2]
            if any(x1 > start - 0.45 * tall and x0 < end + 0.45 * tall for x0, x1 in others):
                continue                # something else is stuck to the number: part of it could be missing
            if _beside(most_ink[light], np.median([s[1] for s in row]), tall, start, end):
                continue                # a thin digit that this version of the picture has lost
            gaps = [b[0] - a[0] - a[2] for a, b in zip(row, row[1:])]
            if gaps and (max(gaps) > 0.75 * tall or min(gaps) < -0.35 * tall):
                continue
            if min(start, mask.shape[1] - end) < 0.25 * tall:
                continue                # too close to the edge: there may be more digits outside
            value = "".join(str(d) for d in kind)
            if len(value) > 1 and value[0] == "0":
                continue                # a round icon read as a zero
            sure = float(p.max(axis=1).min())
            votes[value] += sure
            best[value] = max(best.get(value, 0), sure)
    if not votes:
        return NOTHING
    value = max(votes, key=votes.get)
    share = votes[value] / sum(votes.values())
    if value == "0" or any(len(v) > len(value) and value in v and best[v] > 0.5 for v in votes):
        return Reading(int(value), min(0.5, best[value]))       # a round icon, or a longer number seen as well
    return Reading(int(value), best[value] * min(1.0, 0.25 + share) * (1.0 if votes[value] >= 1.5 else 0.7))
