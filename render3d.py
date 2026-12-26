"""Avatar-specific 3D face rendering and 512-pixel neural decoder."""

import cv2, numpy as np, torch
from engine import Graph
from rig import design


class Face:
    def __init__(self, assets, root, rect=(12, 14, 40, 44)):
        self.root = root
        torch.set_num_threads(1)
        cv2.setNumThreads(1)
        self.basis = torch.tensor(
            np.load(assets / "field.npy"), device="cuda", dtype=torch.float32
        )
        src = np.load(assets / "identity.npz")
        self.f = torch.tensor(src["features"], device="cuda", dtype=torch.half)
        self.warp = Graph(root / "warp_network.onnx", False)
        self.warp.init = {
            k: v
            for k, v in self.warp.init.items()
            if any(k in args for _, _, args, _ in self.warp.steps[77:])
        }
        self.dec = Graph(root / "decoder.onnx", False)
        self.rect = rect
        self.size = None
        self.norm = torch.tensor(
            np.load(assets / "normalization.npy", allow_pickle=False),
            device="cuda",
            dtype=torch.float32,
        )
        assert self.basis.shape == (190, 200704) and self.norm.shape[0] == 190
        self.adjust()

    def project(self, c):
        field = (c @ self.basis).half()
        return self.warp(
            {
                "feature_3d": self.f,
                self.warp.steps[73][0]: field[:-4096].reshape(1, 16, 64, 64, 3),
                self.warp.steps[76][0]: field[-4096:].reshape(1, 1, 64, 64),
            },
            lo=77,
        )

    def adjust(self):
        d = self.dec
        self.channels = []
        self.short = []
        for i, (key, func, args, kw) in enumerate(d.steps):
            if i in (2, 13, 131, 162):
                scale = {2: 1, 13: 1, 131: 2, 162: 4}[i]
                kw = dict(scale_factor=float(scale))
                if scale == 1:
                    func = lambda x, **kwargs: x
            if i in (
                1,
                12,
                24,
                34,
                45,
                55,
                66,
                76,
                87,
                97,
                108,
                118,
                130,
                149,
                161,
                180,
            ):
                # Full-face activation statistics depend on expression. Predict
                # them from the calibrated pose, including for cropped updates.
                j = len(self.channels)
                self.channels.extend([d.init[args[1]].numel()] * 2)
                func = torch.addcmul
                args = [j + 1, args[0], j]
            self.short.append((key, func, args, kw))

        assert sum(self.channels) == self.norm.shape[1]

    def run(self, f, coefficients, rect=None):
        if rect is not None:
            x, y, w, h = rect
            f = f[:, :, y : y + h, x : x + w].contiguous()
        vals = self.dec.init.copy()
        scales = (coefficients @ self.norm).half().view(1, -1, 1, 1)
        vals.update(enumerate(scales.split(self.channels, dim=1)))
        vals["feature"] = f
        for dest, fn, args, kw in self.short:
            vals[dest] = fn(*(vals[k] for k in args), **kw)
        return vals[dest]

    def picture(self, row, rect=None):
        c = torch.as_tensor(design(row), device="cuda")
        p = self.run(self.project(c), c, rect)
        return (p[0].permute(1, 2, 0) * 255 + 0.5).byte().cpu().numpy()
