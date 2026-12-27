"""
Makes digits.npz, the small model that reads numbers in the game. Only for developers.
Draws digits with many fonts, in the style of the game's counter, over moving artwork.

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
    return img


def draw(text, path, r, height=None):
    """The counter as the game shows it. Returns the picture."""
    height = height or int(r.integers(9, 30))           # height of the digits on screen
    S = 6
    font = ImageFont.truetype(path, 100)
    box = font.getbbox("0123456789")
    font = ImageFont.truetype(path, max(8, round(100 * height * S / (box[3] - box[1]))))
    box = font.getbbox(text)
    spread = r.uniform(-0.02, 0.10) * height * S        # space added between two digits
    pad = int(height * S * 0.42)
    W, H = int(box[2] - box[0] + spread * len(text) + 2 * pad), int(box[3] - box[1] + 2 * pad)
    ink, edge = Image.new("L", (W, H), 0), Image.new("L", (W, H), 0)
    x, halo = pad - box[0], max(1, int(height * S * r.uniform(0.05, 0.12)))
    for c in text:
        ImageDraw.Draw(ink).text((x, pad - box[1]), c, font=font, fill=255)
        ImageDraw.Draw(edge).text((x, pad - box[1]), c, font=font, fill=255, stroke_width=halo, stroke_fill=255)
        x += font.getlength(c) + spread
    small = (max(8, W // S), max(8, H // S))
    ink, edge = (cv2.resize(np.asarray(i, np.float32), small, interpolation=cv2.INTER_AREA)[..., None] / 255 for i in (ink, edge))
    plate = artwork(small[1], small[0], r)
    glass = r.uniform(0.55, 0.9)
    plate = plate * (1 - glass) + 255 * glass
    img = plate * (1 - edge) + 254 * edge
    img = img * (1 - ink) + r.uniform(0, 30) * ink
    if r.random() < 0.5:            # BlueStacks scales the game picture
        k = r.uniform(0.75, 1.3)
        img = cv2.resize(cv2.resize(img, None, fx=k, fy=k), small)
    return np.clip(img + r.normal(0, r.uniform(0, 4), img.shape), 0, 255).astype(np.uint8)


def shapes_of(img):
    k = digits.WORK_H / img.shape[0]
    big = cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC)
    for mask in digits._masks(cv2.cvtColor(big, cv2.COLOR_BGR2GRAY)):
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
            rows += [row for row in shapes_of(artwork(40, 160, r).clip(0, 255).astype(np.uint8)) if row][:2]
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
