"""Detect a visible corner sparkle and repair a stationary region in RGB frames."""
from dataclasses import dataclass

import numpy as np
from PIL import Image
from scipy import ndimage, signal, sparse
from scipy.sparse.linalg import splu


@dataclass(frozen=True)
class Region:
    x: int
    y: int
    w: int
    h: int
    sparkle: bool = False


def _sparkle(side, pad=0):
    """An antialiased four-point sparkle made from four circular arcs."""
    half = side / 2
    t = np.abs(np.arange(-pad, side + pad, dtype=np.float32) + .5 - half)
    a = 1.32 * half
    distance = np.hypot(a - t[:, None], a - t) - np.hypot(a, a - half)
    return np.clip(distance + .5, 0, 1) * (np.maximum(t[:, None], t) < half)


def _match(gray, side):
    # Subtract a local mean so gradients and the background color matter little.
    pad = max(2, side // 8)
    size = side + 2 * pad
    if min(gray.shape) < size:
        return 0, 0, 0
    window = max(5, int(side * .35) | 1)

    def edges(img):
        return img - ndimage.uniform_filter(img, window)

    template = edges(_sparkle(side, pad))
    energy = np.sum(template ** 2)
    high = edges(gray)
    match = signal.fftconvolve(high, template[::-1, ::-1], mode="valid")
    y, x = match.shape
    mid = size // 2
    power = ndimage.uniform_filter(high ** 2, size)[mid:mid + y, mid:mid + x] * size**2
    # Ignore tiny variations in uniform areas and compression noise.
    score = match / np.sqrt(np.maximum(power, energy * 5**2) * energy)
    j, i = np.unravel_index(np.argmax(score), score.shape)
    return float(score[j, i]), int(i) + pad, int(j) + pad


def detect(frame):
    """Look for a white sparkle in the lower right. Return None on weak matches."""
    height, width = frame.shape[:2]
    short = min(width, height)
    if short < 48:
        return None
    length = min(short, max(180, round(short * .4)))
    corner = Image.fromarray(frame[-length:, -length:, :3]).convert("L")
    n = min(length, 360)
    small = np.asarray(corner.resize((n, n), Image.Resampling.BILINEAR), np.float32)
    scale = length / n
    min_size = max(9, round(14 / scale))
    max_size = min(n // 2, max(36, round(short * .17 / scale)))
    sizes = {round(v) for v in np.geomspace(min_size, max_size, 27)}
    sizes.update(round(s / scale) for s in (24, 32, 48, 64, 72, 96, 144, 192)
                 if min_size <= s / scale <= max_size)
    score, x, y, side = max((*_match(small, s), s) for s in sizes)
    if score < .45:
        return None

    # Refine the position at original resolution, including odd sizes.
    side = round(side * scale)
    cx, cy = round(x * scale + side / 2), round(y * scale + side / 2)
    radius = int(side * .9) + 8
    x0, y0 = max(0, cx - radius), max(0, cy - radius)
    patch = np.asarray(corner.crop((x0, y0, min(length, cx + radius),
                                    min(length, cy + radius))), np.float32)
    delta = max(3, round(side * .07))
    score, x, y, side = max((*_match(patch, s), s)
                            for s in range(max(9, side - delta), side + delta + 1))
    if score < .62:
        return None
    return Region(width - length + x0 + x, height - length + y0 + y, side, side, True)


class Repair:
    """Precompute a discrete Laplace solve so all frames use the same boundary."""

    def __init__(self, width, height, region):
        x, y, w, h = region.x, region.y, region.w, region.h
        if min(x, y) < 0 or min(w, h) < 1 or x + w > width or y + h > height:
            raise ValueError("Draw a box inside the picture.")
        margin = max(3, round(w * .08)) if region.sparkle else 0
        pad = margin + 2
        left, top = max(0, x - pad), max(0, y - pad)
        right, bottom = min(width, x + w + pad), min(height, y + h + pad)
        self.crop = np.s_[top:bottom, left:right, :3]
        self.size = right - left, bottom - top
        mask = np.zeros(self.size[::-1], dtype=bool)
        if region.sparkle:
            shape = _sparkle(w, pad) > .025
            shape = ndimage.binary_dilation(shape, iterations=margin)
            u, v = left - x + pad, top - y + pad
            mask[:] = shape[v:v + mask.shape[0], u:u + mask.shape[1]]
        else:
            mask[y - top:y - top + h, x - left:x - left + w] = True
        if mask.all():
            raise ValueError("Leave some background outside the selection.")
        self.mask = mask

        # Bound the sparse solve for very large selections. Keep the outside
        # boundary in the sample even when a box touches the frame edge.
        def samples(size):
            return np.rint(np.linspace(0, size - 1, min(size, 144))).astype(int)

        self.rows, self.cols = samples(mask.shape[0]), samples(mask.shape[1])
        low = mask[np.ix_(self.rows, self.cols)]
        self.low = low
        yy, xx = np.nonzero(low)
        n = yy.size
        ids = np.full(low.shape, -1, int)
        ids[low] = np.arange(n)
        degrees = np.zeros(n, np.float32)
        sources, targets = [], []
        self.border = []
        for dy, dx in [(1, 0), (-1, 0), (0, 1), (0, -1)]:
            a, b = yy + dy, xx + dx
            valid = (a >= 0) & (a < low.shape[0]) & (b >= 0) & (b < low.shape[1])
            degrees += valid
            i = np.flatnonzero(valid)
            neighbor = ids[a[i], b[i]]
            inner = neighbor >= 0
            sources.append(i[inner])
            targets.append(neighbor[inner])
            edge = i[~inner]
            self.border.append((edge, a[edge], b[edge]))
        i, j = np.concatenate(sources), np.concatenate(targets)
        adjacent = sparse.csc_matrix((np.ones(i.size, np.float32), (i, j)), shape=(n, n))
        self.solver = splu((sparse.diags(degrees) - adjacent).tocsc(), permc_spec="MMD_AT_PLUS_A")

    def apply(self, frame):
        """Repair in place, leaving pixels outside the mask and alpha untouched."""
        patch = frame[self.crop]
        sample = patch[np.ix_(self.rows, self.cols)]
        rhs = np.zeros((self.solver.shape[0], 3), np.float32)
        for i, y, x in self.border:
            rhs[i] += sample[y, x]
        sample[self.low] = np.clip(np.rint(self.solver.solve(rhs)), 0, 255)
        if sample.shape != patch.shape:
            sample = np.asarray(Image.fromarray(sample).resize(self.size, Image.Resampling.BICUBIC))
        patch[self.mask] = sample[self.mask]
