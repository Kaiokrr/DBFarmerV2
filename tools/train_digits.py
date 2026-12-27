"""
Makes digits.npz, the small model that reads numbers in the game. Only for developers.
Draws digits with many fonts, with the outlines, blur and artwork found in games.

pip install scikit-learn
python tools/train_digits.py FOLDER_WITH_TTF_FONTS
"""

import glob
import os
import re
import sys

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import digits           # noqa: E402

LETTERS = "ACEFHJKLMNPRTUVWXYadefhkmnprtuvwy+%#&?@/=<>*"      # not those that look like a digit


def usable_fonts(folder):
    """Fonts with ten different, solid digits."""
    fonts = []
    for path in sorted(glob.glob(os.path.join(folder, "**", "*.ttf"), recursive=True)):
        name = os.path.basename(path).lower()
        if any(bad in name for bad in ("barcode", "emoji", "symbol", "icon", "noto", "redacted", "blokk", "material")):
            continue
        try:
            font = ImageFont.truetype(path, 60)
            looks = [bytes(font.getmask(d)) for d in "0123456789A"]
        except Exception:
            continue
        if len(set(looks)) == 11 and min(sum(1 for v in m if v > 128) for m in looks) > 60:
            fonts.append(path)
    return fonts


def family(path):
    return re.split(r"[-_\[]", os.path.basename(path))[0].lower()


def artwork(h, w, r):
    small = r.integers(0, 256, (max(2, h // 18), max(2, w // 18), 3), np.uint8)
    img = cv2.resize(small, (w, h), interpolation=cv2.INTER_CUBIC).astype(np.float32)
    if r.random() < 0.6:            # counters often sit on a dark plate
        img = img * r.uniform(0.05, 0.4)
    return img


def draw(text, path, r, height=None, icon=False):
    """A counter as the game could show it. Returns the picture."""
    height = height or int(r.integers(13, 34))          # height of the digits on screen
    S = 4
    font = ImageFont.truetype(path, int(height * S * 1.35))
    box = font.getbbox(text)
    outline = int(r.choice([0, 0, 1, 2, 3])) * S // 2
    pad = int(height * S * 0.45)
    left = pad + (int(height * S * 1.5) if icon else 0)
    W, H = box[2] - box[0] + left + pad, box[3] - box[1] + 2 * pad
    ink = Image.new("L", (W, H), 0)
    edge = Image.new("L", (W, H), 0)
    at = (left - box[0], pad - box[1])
    ImageDraw.Draw(ink).text(at, text, font=font, fill=255)
    if outline:
        ImageDraw.Draw(edge).text(at, text, font=font, fill=255, stroke_width=outline, stroke_fill=255)
    img = artwork(H, W, r)
    if icon:
        c, q = (left * 0.48, H / 2), height * S * 0.6
        kind = r.integers(3)
        angle = np.arange([4, 6, 40][kind]) / [4, 6, 40][kind] * 2 * np.pi + 0.1
        pts = np.int32([(c[0] + q * 0.9 * np.sin(a), c[1] + q * np.cos(a)) for a in angle])
        cv2.fillPoly(img, [pts], [float(v) for v in r.integers(90, 256, 3)])
        cv2.fillPoly(img, [np.int32((pts - c) * 0.5 + c)], [float(v) for v in r.integers(150, 256, 3)])
    ink, edge = np.asarray(ink, np.float32)[..., None] / 255, np.asarray(edge, np.float32)[..., None] / 255
    color = np.array(r.choice([[255, 255, 255], [250, 250, 235], [90, 215, 255], [255, 235, 150]]), np.float32)
    fade = np.linspace(1, r.uniform(0.75, 1), H)[:, None, None]
    img = img * (1 - edge) + edge * r.uniform(0, 45)
    if not outline:                 # no outline: the plate must be dark for the text to be readable
        img = img * 0.35
    img = img * (1 - ink) + ink * color * fade
    img = cv2.resize(img, None, fx=1 / S, fy=1 / S, interpolation=cv2.INTER_AREA)
    if r.random() < 0.5:            # BlueStacks scales the game picture
        k = r.uniform(0.85, 1.2)
        img = cv2.resize(cv2.resize(img, None, fx=k, fy=k), img.shape[1::-1])
    img = np.clip(img + r.normal(0, r.uniform(0, 5), img.shape), 0, 255).astype(np.uint8)
    return img


def shapes_of(img):
    k = digits.WORK_H / img.shape[0]
    big = cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC)
    for _, mask in digits._masks(cv2.cvtColor(big, cv2.COLOR_BGR2GRAY)):
        yield [s[4] for s in digits._line(mask)[0]]


def samples(fonts, rounds, seed):
    r = np.random.default_rng(seed)
    X, y = [], []
    for _ in range(rounds):
        for path in fonts:
            text = "".join(r.permutation(list("0123456789"))[:5])
            try:
                img = draw(text, path, r)
            except Exception:
                continue
            for row in shapes_of(img):
                if len(row) == 5:
                    X.append(digits.features(row))
                    y += [int(c) for c in text]
            letters = "".join(r.choice(list(LETTERS), 4))
            rows = [row for row in shapes_of(draw(letters, path, r)) if row][:3]
            # Pieces of artwork
            rows += [row for row in shapes_of(artwork(40, 160, r).astype(np.uint8)) if row][:2]
            for row in rows:
                X.append(digits.features(row))
                y += [digits.OTHER] * len(row)
    return np.concatenate(X), np.asarray(y)


def main():
    from sklearn.neural_network import MLPClassifier
    fonts = usable_fonts(sys.argv[1])
    families = sorted({family(f) for f in fonts})
    test = [f for f in fonts if family(f) in families[::6]]         # the exam uses families never seen
    train = [f for f in fonts if f not in test]
    print(len(train), "fonts to learn,", len(test), "kept for the exam")
    X, y = samples(train, 5, 1)
    A, b = samples(test, 2, 2)
    mean, std = X.mean(0), X.std(0) + 1e-3
    net = MLPClassifier((96,), alpha=2e-3, early_stopping=True, random_state=0, max_iter=60)
    net.fit((X - mean) / std, y)
    print(len(y), "shapes learned, exam:", round(net.score((A - mean) / std, b), 4))
    np.savez_compressed(digits.MODEL_PATH, mean=mean.astype(np.float16), std=std.astype(np.float32),
                        w1=net.coefs_[0].astype(np.float16), b1=net.intercepts_[0].astype(np.float16),
                        w2=net.coefs_[1].astype(np.float16), b2=net.intercepts_[1].astype(np.float16))
    print(os.path.getsize(digits.MODEL_PATH) // 1024, "KB")


if __name__ == "__main__":
    main()
