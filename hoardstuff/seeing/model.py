"""The model that looks at pictures: SigLIP 2 (B/32, 256 pixels) by Google, under the Apache License 2.0.

It turns a picture into 768 numbers, which lie close to those of words that describe it. Its other half does the
same with words. For the list of words, scripts/make_words.py runs that one beforehand. A server only needs it to
search for any phrase, which is a choice of its own: see reading.py.

It is a plain vision transformer, so numpy is all it takes. A larger library for models would be quicker, but there
is none for the image that HoardStuff runs in.

The weights are kept as whole numbers of one byte, in a file that is read as needed and never held in memory as a
whole. A picture takes one core of a small machine a second or so."""

import json
import math
import os
from pathlib import Path

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")  # the other cores are for whoever opens a page meanwhile

import numpy as np  # noqa: E402

AT_ONCE = 8
FINE = 32767  # the numbers are kept as whole ones of two bytes, this times as large
ONE_A_LAYER = "encoderblock/LayerNorm_0/scale"
ROWS = 8192  # of a large table at a time
START = 64 * 1024  # where the numbers begin, after the list of what is where


class BadModel(ValueError):
    """What was downloaded isn't the model."""


# ---- from Google's file to ours


def _arrays(source: Path):
    """The arrays in the first part of a .npz file, each as its name, its shape and where its numbers begin. The
    list of contents is at the end of such a file, which we don't have, so this goes from one to the next."""
    size = source.stat().st_size
    with source.open("rb") as file:
        at = 0
        while at < size:
            file.seek(at)
            head = file.read(30)
            if head[:4] != b"PK\3\4" or head[6] & 8:
                raise BadModel("not the file it should be")
            name = file.read(int.from_bytes(head[26:28], "little")).decode()
            file.seek(int.from_bytes(head[28:30], "little"), 1)
            np.lib.format.read_magic(file)
            shape, _fortran, kind = np.lib.format.read_array_header_1_0(file)
            at = file.tell()
            yield name.removesuffix(".npy"), shape, at
            at += math.prod(shape) * kind.itemsize


def flat(name: str, kernel):
    """As two dimensions: what comes in and what goes out. Attention has its heads apart in the file, which are the
    last two of what comes out, or for "out" the first two of what comes in."""
    into = kernel.shape[0] if "Attention" in name and "/out/" not in name else math.prod(kernel.shape[:-1])
    return kernel.reshape(into, -1)


def convert(source: Path, target: Path, half: str = "img", more: dict | None = None) -> None:
    """Writes one half of the model the way _Half reads it, with some *more* arrays. Goes layer by layer, to need
    little memory."""
    contents, at = {}, START
    with target.open("wb") as out:

        def put(name: str, array) -> None:
            nonlocal at
            out.seek(at)
            out.write(array.tobytes())
            contents.setdefault(name, []).append([at, list(array.shape), array.dtype.str])
            at += array.nbytes

        for name, array in (more or {}).items():
            put(name, array)
        for name, shape, begins in _arrays(source):
            if not name.startswith(f"params/{half}/"):
                continue
            name = name.removeprefix(f"params/{half}/")
            whole = np.memmap(source, np.float32, "r", begins, shape)
            if name.endswith("Attention_0/query/kernel"):
                contents["heads"] = shape[-2]
            elif name == "embedding/kernel":
                contents["patch"] = shape[0]
            if name.endswith("Embed_0/embedding"):  # one row for each piece of a word, and by far the largest
                scales = []
                for start in range(0, len(whole), ROWS):
                    part = np.asarray(whole[start : start + ROWS])
                    scales.append(np.abs(part).max(axis=1, keepdims=True) / 127)
                    put(name, np.rint(part / scales[-1]).astype(np.int8))
                rows = contents[name]  # they follow each other
                contents[name] = [[rows[0][0], list(shape), rows[0][2]]]
                put(f"{name}:scale", np.concatenate(scales))
                continue
            for part in whole if "encoderblock" in name else [whole]:
                if not name.endswith("kernel"):
                    put(name, np.asarray(part).reshape(-1))
                    continue
                part = np.asarray(flat(name, part))
                scale = np.abs(part).max(axis=0) / 127
                put(name, np.rint(part / scale).astype(np.int8))
                put(f"{name}:scale", scale)
        told = json.dumps(contents).encode()
        if len(told) > START:
            raise BadModel("too much in it")
        out.seek(0)
        out.write(told.ljust(START))


# ---- looking


def _gelu(x):
    y = x * x
    y *= 0.044715
    y += 1
    y *= x
    y *= math.sqrt(2 / math.pi)
    np.tanh(y, out=y)
    y += 1
    y *= x
    y *= 0.5
    return y


def unit(numbers):
    return numbers / np.linalg.norm(numbers, axis=-1, keepdims=True)


class Half:
    """What both halves of the model do alike."""

    def __init__(self, file: Path):
        self.all = np.memmap(file, np.uint8, "r")
        try:
            self.contents = json.loads(bytes(self.all[:START]))
        except ValueError as error:
            raise BadModel("not the file it should be") from error
        self.heads = self.contents.get("heads", 12)  # the first files had no word on it
        self.layers = len(next(rows for name, rows in self.contents.items() if name.endswith(ONE_A_LAYER)))

    def _get(self, name: str, layer: int = 0):
        at, shape, kind = self.contents[name][layer]
        return np.frombuffer(self.all, kind, math.prod(shape), at).reshape(shape)

    def _dense(self, x, name: str, layer: int = 0):
        x = x @ self._get(f"{name}/kernel", layer).astype(np.float32)
        x *= self._get(f"{name}/kernel:scale", layer)
        x += self._get(f"{name}/bias", layer)
        return x

    def _norm(self, x, name: str, layer: int = 0):
        x = x - x.mean(-1, keepdims=True)
        x /= np.sqrt(np.square(x).mean(-1, keepdims=True) + 1e-6)
        x *= self._get(f"{name}/scale", layer)
        x += self._get(f"{name}/bias", layer)
        return x

    def _attend(self, asking, x, name: str, layer: int = 0):
        def heads(of, part):
            of = self._dense(of, f"{name}/MultiHeadDotProductAttention_0/{part}", layer)
            return of.reshape(*of.shape[:2], self.heads, -1).transpose(0, 2, 1, 3)

        query, key, value = heads(asking, "query"), heads(x, "key"), heads(x, "value")
        heed = query @ key.transpose(0, 1, 3, 2)
        heed /= math.sqrt(query.shape[-1])
        heed -= heed.max(-1, keepdims=True)
        np.exp(heed, out=heed)
        heed /= heed.sum(-1, keepdims=True)
        found = (heed @ value).transpose(0, 2, 1, 3).reshape(*asking.shape)
        return self._dense(found, f"{name}/MultiHeadDotProductAttention_0/out", layer)

    def _think(self, x, name: str, layer: int = 0):
        x = _gelu(self._dense(x, f"{name}/MlpBlock_0/Dense_0", layer))
        return self._dense(x, f"{name}/MlpBlock_0/Dense_1", layer)

    def _blocks(self, x, name: str):
        for layer in range(self.layers):
            near = self._norm(x, f"{name}/LayerNorm_0", layer)
            x += self._attend(near, near, name, layer)
            x += self._think(self._norm(x, f"{name}/LayerNorm_1", layer), name, layer)
        return x


class See(Half):
    """The half that looks at pictures."""

    def __init__(self, file: Path):
        super().__init__(file)
        self.patch = self.contents.get("patch", 32)
        places = self._get("pos_embedding").size // self._get("MAPHead_0/probe").size
        self.side = self.patch * math.isqrt(places)

    def _look(self, pictures):
        """The numbers for each picture, from its pixels as whole numbers up to 255."""
        count, across, patch = len(pictures), self.side // self.patch, self.patch
        x = pictures.astype(np.float32)
        x /= 127.5
        x -= 1
        x = x.reshape(count, across, patch, across, patch, 3).transpose(0, 1, 3, 2, 4, 5).reshape(count, across**2, -1)
        x = self._dense(x, "embedding")
        x += self._get("pos_embedding").reshape(across**2, -1)
        x = self._norm(self._blocks(x, "Transformer/encoderblock"), "Transformer/encoder_norm")
        probe = np.broadcast_to(self._get("MAPHead_0/probe"), (count, 1, x.shape[-1]))
        x = self._attend(probe, x, "MAPHead_0")
        x += self._think(self._norm(x, "MAPHead_0/LayerNorm_0"), "MAPHead_0")
        return unit(x[:, 0])

    def look(self, pictures: list):
        """The numbers of PIL pictures. It sees each as a square, as it was taught to."""
        found = []
        for start in range(0, len(pictures), AT_ONCE):
            size = (self.side, self.side)
            some = [np.asarray(one.convert("RGB").resize(size, 2)) for one in pictures[start : start + AT_ONCE]]
            found.append(self._look(np.stack(some)))
        return np.concatenate(found)
