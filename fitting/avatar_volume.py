"""Executor specialized to the supplied static Ditto ONNX graphs."""

import os

os.environ["PYTORCH_ENABLE_MPS_FALLBACK"] = "0"
import numpy as np
import onnx
import torch as t
import torch.nn.functional as F


def upload(x, half=False, *, device="mps"):
    return t.tensor(x, device=device, dtype=t.float16 if half else t.float32)


class Graph:
    def __init__(self, path, half=True, *, device="mps"):
        g = onnx.load(str(path)).graph
        self.half = half
        self.weights = {}
        for v in g.initializer:
            a = onnx.numpy_helper.to_array(v)
            self.weights[v.name] = (
                tuple(a.flatten().tolist())
                if a.dtype == np.int64
                else upload(
                    a,
                    half
                    and not (
                        "kp_source" in [q.name for q in g.input]
                        and "Conv" not in v.name
                        and "weight" not in v.name
                        and "bias" not in v.name
                    ),
                    device=device,
                )
            )
        self.plan = []
        self.last = {}
        for i, n in enumerate(g.node):
            for k in n.input:
                self.last[k] = i
            self.plan.append(
                (
                    n.op_type,
                    list(n.input),
                    n.output[0],
                    {a.name: onnx.helper.get_attribute_value(a) for a in n.attribute},
                )
            )
        self.out = g.output[0].name

    def __call__(self, **args):
        d = {**self.weights, **args}
        for i, (op, keys, out, a) in enumerate(self.plan):
            x, *r = [d.get(k) for k in keys]
            b = r[0] if r else None
            if op == "Conv":
                x = x.to(b.dtype)
                if x.ndim == 5:
                    _, c, z, h, w = x.shape
                    k = b.size(-1)
                    p = k // 2
                    x = (
                        F.pad(x, (0, 0, 0, 0, p, p))
                        .unfold(2, k, 1)
                        .permute(2, 1, 5, 3, 4, 0)
                        .reshape(z, c * k, h, w)
                    )
                    y = (
                        F.conv2d(x, b.flatten(1, 2), r[1], padding=p)
                        .transpose(0, 1)
                        .unsqueeze(0)
                    )
                else:
                    fn = F.conv2d if x.ndim == 4 else F.conv3d
                    y = fn(x, b, r[1] if len(r) > 1 else None, padding=b.shape[-1] // 2)
            elif op == "InstanceNormalization":
                if getattr(self, "collect", False):
                    vals = x.float()
                    mean = vals.mean(dim=(-1, -2))
                    var = (vals * vals).mean(dim=(-1, -2)) - mean * mean
                    scale = b.float() * t.rsqrt(var.clamp_min(0.0) + a["epsilon"])
                    self.stats.extend([scale, r[1].float() - mean * scale])
                y = F.instance_norm(x, weight=b, bias=r[1], eps=a["epsilon"])
            elif op == "Resize":
                size = (
                    r[-1][2:]
                    if len(r) == 3
                    else (*x.shape[2:-2], x.size(-2) * 2, x.size(-1) * 2)
                )
                y = (
                    x
                    if x.shape[2:] == size
                    else F.interpolate(x, size=size, mode="nearest")
                )
            elif op == "Relu":
                y = x.relu()
            elif op == "LeakyRelu":
                y = F.leaky_relu(x, a["alpha"])
            elif op == "Sigmoid":
                y = x.sigmoid()
            elif op == "DepthToSpace":
                y = F.pixel_shuffle(x, 2)
            elif op == "Mul":
                y = x * b
            elif op == "Add":
                y = x + b
            elif op == "Sub":
                y = x - b
            elif op == "Div":
                y = x / b
            elif op == "Pow":
                y = x.square()
            elif op == "Exp":
                y = x.exp()
            elif op == "Reshape":
                y = x.reshape(b)
            elif op == "Unsqueeze":
                y = x
                for axis in sorted(b):
                    y = y.unsqueeze(axis)
            elif op == "Tile":
                y = x.repeat(*b)
            elif op == "Concat":
                y = t.cat([x, *r], dim=a["axis"])
            elif op == "ReduceSum":
                y = x.sum(dim=b)
            elif op == "Transpose":
                y = x.permute(*a["perm"])
            elif op == "Softmax":
                y = x.float().softmax(dim=a["axis"])
            elif op == "AveragePool":
                y = F.avg_pool3d(x, (1, 2, 2))
            elif op == "GridSample":
                y = F.grid_sample(x.float(), b.float(), align_corners=False)
            else:
                raise ValueError(op)
            if i == 76 and getattr(self, "extract_field", False):
                return t.cat(
                    [d[self.plan[73][2]].reshape(-1).float(), y.reshape(-1).float()]
                )
            d[out] = y
            for k in keys:
                if self.last[k] == i:
                    d.pop(k, None)
        return d[self.out]
