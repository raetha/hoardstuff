"""Works out how each model that looks at pictures would see each word in hoardstuff/seeing/words.py, and writes that
to hoardstuff/seeing/numbers. Run it after a change to the words or the models, never on a server.

    .venv/bin/pip install sentencepiece
    .venv/bin/python scripts/make_words.py /tmp/words [small medium large]

It downloads the models (1.5, 1.5 and 4.5 GB) to that folder, with about 2,600 pictures of public domain works from
the Metropolitan Museum of Art and 1,500 photos of Open Images. They say how alike a word and a picture are when they
have nothing to do with each other, which differs from word to word. Looking at them takes a few minutes with the
small model and hours with the large one. That is only done once: after that, new words take a minute or two."""

import csv
import io
import os
import random
import shutil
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
PHOTOS = "https://storage.googleapis.com/openimages/2018_04/validation/validation-images-with-rotation.csv"
PHOTO = "https://open-images-dataset.s3.amazonaws.com/validation/{}.jpg"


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
        blocks = "Encoder_0/encoderblock"
        self.heads = self._array(f"{blocks}/MultiHeadDotProductAttention_0/query/kernel").shape[-2]
        self.layers = len(self._array(f"{blocks}/LayerNorm_0/scale"))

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

    return _fetched(folder, MUSEUM, numbers)


def photos(folder: Path) -> list[Path]:
    folder.mkdir(exist_ok=True)
    listed = download(PHOTOS, folder.with_suffix(".csv"))
    names = sorted(row["ImageID"] for row in csv.DictReader(listed.read_text().splitlines()))
    return _fetched(folder, PHOTO, random.Random(1).sample(names, 1500))


def _fetched(folder: Path, address: str, names) -> list[Path]:
    def one(name) -> Path | None:
        target = folder / f"{name}.jpg"
        if not target.exists():
            answer = requests.get(address.format(name), timeout=60, stream=True)
            if answer.status_code != 200 or int(answer.headers.get("Content-Length", 0)) > 3_000_000:
                return None
            picture = Image.open(io.BytesIO(answer.content))
            picture.draft("RGB", (640, 640))
            picture = picture.convert("RGB")
            picture.thumbnail((512, 512))
            picture.save(target, quality=88)
        return target

    with ThreadPoolExecutor(16) as pool:
        return sorted(filter(None, pool.map(one, names)))


def looked(folder: Path, which: fetching.Model, weights: Path):
    """The numbers of the museum's pictures and of the photos, which don't change with the words."""
    found = []
    for name, pictures in (("museum", sample), ("photos", photos)):
        done = folder / f"{which.name}-{name}.npy"
        if not done.exists():
            small = folder / f"{which.name}.bin"
            if not small.exists():
                with weights.open("rb") as whole, (folder / "half").open("wb") as half:
                    shutil.copyfileobj(io.BytesIO(whole.read(which.size)), half)
                model.convert(folder / "half", small)
            see = model.See(small)
            np.save(done, np.concatenate([see.look([Image.open(one)]) for one in pictures(folder / name)]))
        found.append(np.load(done))
    return found


def _asked(word) -> str:
    return "\n".join(word.asked)


def numbers_of(say: Say, before: Path):
    """The numbers of each word. A word that is asked for as before keeps those it has, since the large model takes
    a second or more for each text."""
    known = {}
    if before.exists():
        with np.load(before) as found:
            known = dict(zip(found["asked"].tolist(), found["numbers"] / model.FINE, strict=True))
    new = {_asked(word): word.asked for word in words.ALL.values() if _asked(word) not in known}
    said = iter(say.say([text for asked in new.values() for text in asked]) if new else ())
    known |= {key: np.mean([next(said) for _text in asked], axis=0) for key, asked in new.items()}
    return model.unit(np.stack([known[_asked(word)] for word in words.ALL.values()]).astype(np.float32))


def keep_usual(name: str, museum, photos) -> None:
    """The same for a phrase that nobody thought of yet: from the middle of all pictures and how they lie around it,
    which gives exactly what comparing it with each of them would. Only half of the table, since it is symmetric."""
    middle = (museum.mean(0) + photos.mean(0)) / 2
    apart = sum((one - middle).T @ (one - middle) / len(one) for one in (museum, photos)) / 2
    half = apart[np.triu_indices(len(middle))]
    scale = np.abs(half).max()
    np.savez_compressed(
        judging.FOLDER / f"{name}-usual.npz", middle=middle.astype(np.float32),
        apart=(half / scale).astype(np.float16), scale=np.float32(scale),
    )  # fmt: skip


def main(folder: Path, size: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    which = fetching.MODELS[size]
    weights = download(fetching.ADDRESS.format(which.file), folder / f"{which.name}.npz")
    say = Say(weights, download(TOKENS, folder / "tokens.model"))
    museum, photos = looked(folder, which, weights)
    means = numbers_of(say, judging.FOLDER / f"{which.name}.npz")
    # Art and photos count as much, however many there are of each.
    alike = [pictures @ means.T for pictures in (museum, photos)]
    usual = np.mean([one.mean(0) for one in alike], axis=0)
    spread = np.sqrt(np.mean([np.square(one - usual).mean(0) for one in alike], axis=0))
    np.savez_compressed(
        judging.FOLDER / f"{which.name}.npz", keys=np.array(list(words.ALL)),
        asked=np.array([_asked(word) for word in words.ALL.values()]),
        numbers=np.rint(means * model.FINE).astype(np.int16),
        usual=usual.astype(np.float32), spread=spread.astype(np.float32),
    )  # fmt: skip
    keep_usual(which.name, museum, photos)
    found = Counter(key for one in museum for key in judging.judge(which.name, one, words.for_type(None)))
    print(size, ", ".join(f"{key} {found[key]}" for key in words.ALL))


if __name__ == "__main__":
    for chosen in sys.argv[2:] or fetching.MODELS:
        main(Path(sys.argv[1]), chosen)
