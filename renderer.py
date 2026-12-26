import torch, cv2, numpy as np
from render3d import Face
from rig import N

QUALITY = [
    cv2.IMWRITE_JPEG_QUALITY,
    95,
    cv2.IMWRITE_JPEG_SAMPLING_FACTOR,
    cv2.IMWRITE_JPEG_SAMPLING_FACTOR_444,
]


def jpg(rgb):
    ok, b = cv2.imencode(".jpg", cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), QUALITY)
    if not ok:
        raise RuntimeError("Could not encode a face")
    return b.tobytes()


class Renderer:
    """Compute a new expression for every speech frame.
    Only peripheral hair and background use lower temporal resolution.
    """

    def __init__(self, assets, models):
        self.face = Face(assets, models)
        self.rect = (14, 16, 36, 40)
        self.x, self.y, w, h = [i * 8 for i in self.rect]
        self.region = np.s_[self.y : self.y + h, self.x : self.x + w]
        # Suppress the 3x3 convolution boundary around the detail region.
        yy, xx = np.mgrid[:h, :w]
        d = np.minimum(np.minimum(yy, h - 1 - yy), np.minimum(xx, w - 1 - xx))
        u = np.clip((d - 12.0) / 29.0, 0, 1)
        self.weight = (u * u * (3 - 2 * u)).astype("f")[:, :, None]
        self.rest = self.face.picture(np.zeros(N, "f"))
        self.face.picture(np.zeros(N, "f"), self.rect)

    @torch.inference_mode()
    def group(self, rows, prior=None):
        out = []
        if prior is None:
            prior = self.face.picture(rows[0])
            out.append(jpg(prior))
            rows = rows[1:]
        if not len(rows):
            return out, prior
        after = self.face.picture(rows[-1])
        for i, row in enumerate(rows[:-1]):
            u = (i + 1) / len(rows)
            rgb = cv2.addWeighted(prior, 1 - u, after, u, 0)
            core = self.face.picture(row, self.rect)
            a = rgb[self.region]
            a[:] = np.clip(a + (core.astype("f") - a) * self.weight + 0.5, 0, 255)
            out.append(jpg(rgb))
        out.append(jpg(after))
        return out, after
