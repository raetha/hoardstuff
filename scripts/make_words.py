"""Works out how the model that looks at pictures would see each word in hoardstuff/seeing/words.py, and writes
words.npz beside it. Run it after a change to the words or the model, never on a server.

    .venv/bin/pip install sentencepiece
    .venv/bin/python scripts/make_words.py /tmp/words

It downloads 1.5 GB of model and about 2,600 pictures of public domain works from the Metropolitan Museum of Art to
that folder, and takes a few minutes. The pictures say how alike a word and a picture are when they have nothing to
do with each other, which differs from word to word."""

import io
import os
import random
import sys
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

os.environ.setdefault("OPENBLAS_NUM_THREADS", str(os.cpu_count()))
sys.path.insert(0, str(Path(__file__).parent.parent))

import numpy as np  # noqa: E402
import requests  # noqa: E402
from django.conf import settings  # noqa: E402
from PIL import Image  # noqa: E402

settings.configure(USE_I18N=False)
from hoardstuff.seeing import fetching, judging, model, words  # noqa: E402

TOKENS = "https://storage.googleapis.com/big_vision/gemma_tokenizer.model"
MUSEUM = "https://storage.googleapis.com/gcs-public-data--met/{}/0.jpg"
# Paintings, drawings, prints, ceramics, jewelry, sculpture and textiles: ranges of numbers, and how many of each.
SAMPLE = (
    (435700, 438200, 700), (10100, 13400, 500), (188000, 210000, 700), (440000, 460000, 600), (543000, 560000, 600),
    (240000, 260000, 400), (80000, 110000, 500), (1, 9000, 400), (36000, 60000, 300),
)  # fmt: skip
USUAL = ("{}", "a painting of {}", "a photo of {}")


def download(url: str, target: Path) -> Path:
    if not target.exists():
        part = target.with_suffix(".part")
        with requests.get(url, stream=True, timeout=30) as answer, part.open("wb") as out:
            answer.raise_for_status()
            for some in answer.iter_content(1 << 20):
                out.write(some)
        part.rename(target)
    return target


class Say(model.See):
    """The other half of the model, which reads. It works the same, with weights that weren't made smaller."""

    def __init__(self, weights: Path, tokens: Path):
        import sentencepiece

        self.file, self.known = zipfile.ZipFile(weights), {}
        self.pieces = sentencepiece.SentencePieceProcessor(model_file=str(tokens))

    def _array(self, name: str):
        if name not in self.known:
            with self.file.open(f"params/txt/{name}.npy") as file:
                self.known[name] = np.lib.format.read_array(file)
        return self.known[name]

    def _get(self, name: str, layer: int = 0):
        if name.endswith(":scale"):
            return np.float32(1)
        found = self._array(name)
        found = found[layer] if "encoderblock" in name else found
        return model.flat(name, found) if name.endswith("kernel") else found.reshape(-1)

    def say(self, texts: list[str]):
        found = []
        for start in range(0, len(texts), 16):
            numbers = [(self.pieces.encode(text.lower()) + [1] * 64)[:63] + [1] for text in texts[start : start + 16]]
            x = self._array("Embed_0/embedding")[np.array(numbers)] + self._array("pos_embedding")
            x = self._norm(self._blocks(x, "Encoder_0/encoderblock"), "Encoder_0/encoder_norm")
            found.append(model.unit(self._dense(x[:, -1], "head")))
        return np.concatenate(found)


def sample(folder: Path) -> list[Path]:
    folder.mkdir(exist_ok=True)
    chance = random.Random(1)
    numbers = [number for first, last, count in SAMPLE for number in chance.sample(range(first, last), count)]

    def one(number: int) -> Path | None:
        target = folder / f"{number}.jpg"
        if not target.exists():
            answer = requests.get(MUSEUM.format(number), timeout=60, stream=True)
            if answer.status_code != 200 or int(answer.headers.get("Content-Length", 0)) > 3_000_000:
                return None
            picture = Image.open(io.BytesIO(answer.content))
            picture.draft("RGB", (640, 640))
            picture = picture.convert("RGB")
            picture.thumbnail((512, 512))
            picture.save(target, quality=88)
        return target

    with ThreadPoolExecutor(16) as pool:
        return sorted(filter(None, pool.map(one, numbers)))


def looked(folder: Path, weights: Path):
    """The numbers of the museum's pictures, which don't change with the words."""
    done = folder / f"{fetching.NAME}.npy"
    if not done.exists():
        small = folder / "model.bin"
        with weights.open("rb") as whole, (folder / "half").open("wb") as half:
            half.write(whole.read(fetching.SIZE))
        model.convert(folder / "half", small)
        see, pictures = model.See(small), sample(folder / "pictures")
        np.save(done, np.concatenate([see.look([Image.open(one)]) for one in pictures]))
    return np.load(done)


def main(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    weights = download(fetching.ADDRESS, folder / "whole.npz")
    say, pictures = Say(weights, download(TOKENS, folder / "tokens.model")), looked(folder, weights)
    asks = {key: word.asks or tuple(one.format(key) for one in USUAL) for key, word in words.ALL.items()}
    said = iter(say.say([text for texts in asks.values() for text in texts]))
    means = model.unit(np.stack([np.mean([next(said) for _text in texts], axis=0) for texts in asks.values()]))
    alike = pictures @ means.T
    np.savez(
        judging.FILE, keys=np.array(list(words.ALL)), numbers=np.rint(means * model.FINE).astype(np.int16),
        usual=alike.mean(0).astype(np.float32), spread=alike.std(0).astype(np.float32),
    )  # fmt: skip
    found = Counter(key for one in pictures for key in judging.judge(one, words.for_type(None)))
    for key in words.ALL:
        print(f"{key}: {found[key]} of {len(pictures)}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
