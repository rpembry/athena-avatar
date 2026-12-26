import torch
import torch.nn.functional as F
import onnx
from onnx import numpy_helper


def read(path):
    net = onnx.load(str(path))
    ini = {i.name: numpy_helper.to_array(i).copy() for i in net.graph.initializer}
    return net.graph.node, ini


class Graph:
    def __init__(self, path, channels=True):
        nodes, init = read(path)
        self.sizes = {k: v.tolist() for k, v in init.items() if v.size < 20}
        self.init = {
            k: torch.from_numpy(v).to(device="cuda", dtype=torch.half)
            for k, v in init.items()
        }
        self.steps = []
        for n in nodes:
            a = {a.name: onnx.helper.get_attribute_value(a) for a in n.attribute}
            kind = n.op_type
            keys = list(n.input)
            if kind == "Conv":
                w = self.init[keys[1]]
                if channels:
                    fmt = torch.channels_last if w.ndim == 4 else torch.channels_last_3d
                    self.init[keys[1]] = w.contiguous(memory_format=fmt)
                fn = F.conv2d if w.ndim == 4 else F.conv3d
                opt = dict(
                    padding=tuple(a["pads"][: w.ndim - 2]), stride=tuple(a["strides"])
                )
            elif kind == "Resize":
                if len(keys) > 3:
                    opt = dict(size=tuple(self.sizes[keys[3]][2:]))
                else:
                    opt = dict(scale_factor=tuple(self.sizes[keys[2]][2:]))
                keys = keys[:1]
                fn = F.interpolate
            elif kind == "Reshape":
                fn = torch.reshape
                opt = dict(shape=tuple(self.sizes[keys[1]]))
                keys = keys[:1]
            elif kind == "GridSample":
                fn = F.grid_sample
                opt = dict(align_corners=bool(a["align_corners"]))
            elif kind == "AveragePool":
                fn = F.avg_pool3d
                opt = dict(kernel_size=a["kernel_shape"], stride=a["strides"])
            elif kind == "Concat":
                fn = lambda *x, dim: torch.cat(x, dim)
                opt = dict(dim=a["axis"])
            elif kind == "Tile":
                fn = torch.tile
                opt = dict(dims=tuple(self.sizes[keys[1]]))
                keys = keys[:1]
            elif kind == "ReduceSum":
                fn = torch.sum
                opt = dict(dim=tuple(self.sizes[keys[1]]), keepdim=bool(a["keepdims"]))
                keys = keys[:1]
            elif kind == "Unsqueeze":
                fn = lambda x, dims: (
                    x.unsqueeze(dims[0])
                    if len(dims) == 1
                    else x.unsqueeze(dims[0]).unsqueeze(dims[1])
                )
                opt = dict(dims=self.sizes[keys[1]])
                keys = keys[:1]
            elif kind == "Transpose":
                fn = torch.permute
                opt = dict(dims=a["perm"])
            elif kind == "InstanceNormalization":
                fn = lambda x, w, b: F.group_norm(x, x.shape[1], w, b)
                opt = {}
            else:
                fn = {
                    "DepthToSpace": F.pixel_shuffle,
                    "Relu": torch.relu,
                    "LeakyRelu": F.leaky_relu,
                    "Mul": torch.mul,
                    "Add": torch.add,
                    "Pow": torch.pow,
                    "Sub": torch.sub,
                    "Exp": torch.exp,
                    "Div": torch.div,
                    "Softmax": F.softmax,
                    "Sigmoid": torch.sigmoid,
                }[kind]
                opt = {
                    "DepthToSpace": dict(upscale_factor=2),
                    "LeakyRelu": dict(negative_slope=a.get("alpha", 0.01)),
                    "Softmax": dict(dim=1),
                }.get(kind, {})
            self.steps.append((n.output[0], fn, keys, opt))

    def __call__(self, inputs, lo=0, hi=1000, return_all=False):
        vals = self.init.copy()
        vals.update(inputs)
        for i, (dest, fn, keys, kwargs) in enumerate(self.steps[lo:hi]):
            vals[dest] = fn(*(vals[k] for k in keys), **kwargs)
        if return_all:
            return vals
        return vals[dest]
