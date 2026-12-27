#!/usr/bin/env python3
"""Measures what downloads need, and compares it with what people are told (hoardstuff/needs.py).

    python3 scripts/check_needs.py          asks the servers how large each file is
    python3 scripts/check_needs.py small    also downloads that model, and measures what it leaves on the disk and the
                                            memory it takes. Give several, or "all" (7.6 GB)

Ends with an error when anything takes more than is said, or far less."""

import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "hoardstuff.settings")
os.environ["HOARDSTUFF_DATA_DIR"] = tempfile.mkdtemp(prefix="hoardstuff-needs-")

import django  # noqa: E402

django.setup()

import requests  # noqa: E402
from django.core.management import call_command  # noqa: E402

from hoardstuff import needs  # noqa: E402
from hoardstuff.lookup.http import getting, user_agent  # noqa: E402
from hoardstuff.plugins import fetched, running  # noqa: E402
from hoardstuff.seeing import fetching  # noqa: E402

LOW = 0.5  # of what is said. Less than that is worth saying anew
wrong = []


def compare(what: str, said: int, found: int | None) -> None:
    fine = found is not None and LOW * said <= found <= said
    shown = "no answer" if found is None else needs.size(found)
    print(f"{'fine ' if fine else 'WRONG'}  {what}: {needs.size(said)} said, {shown} found")
    if not fine:
        wrong.append(what)


def whole(url: str) -> int | None:
    """How large a file is, straight from its server."""
    try:
        with getting(url, {"User-Agent": user_agent()}, (10, 30)) as answer:
            return int(answer.headers["Content-Length"]) if answer.status_code == 200 else None
    except requests.RequestException, KeyError, ValueError:
        return None


def peak() -> int:
    """The most memory this process had, in bytes."""
    lines = Path("/proc/self/status").read_text().splitlines()
    return next(int(line.split()[1]) * 1024 for line in lines if line.startswith("VmHWM"))


def in_a_child(work) -> int:
    """What *work* adds to the memory of a process that has everything else already."""
    reading, writing = os.pipe()
    if not os.fork():
        Path("/proc/self/clear_refs").write_text("5")  # the peak counts from here
        before = peak()
        work()
        os.write(writing, str(peak() - before).encode())
        os._exit(0)
    os.close(writing)
    os.wait()
    return int(os.read(reading, 100) or 0)


def look(file: Path) -> None:
    from PIL import Image

    from hoardstuff.numbers import np
    from hoardstuff.seeing.looking import LOOKED_AT_ONCE

    sight, weights = running.sight().feature, fetching.opened(file)
    side = sight.side(weights)
    square = np.asarray(Image.new("RGB", (900, 700), "#8fa0c8").resize((side, side)))
    sight.look(weights, np.stack([square] * LOOKED_AT_ONCE))


def measure_plugins() -> None:
    """What plugins need, by what their plugin.json says."""
    for file in (file for installed in running.loaded().values() for file in fetched.files_of(installed)):
        name = f"{file.spec['name']} of {file.installed.key}"
        found = whole(file.spec["address"])
        compare(f"{name}, download when the server can't be asked", file.spec["usual"] * needs.MB, found)
        if found:
            file.fetch()
            said = file.takes(found)
            compare(f"{name}, on the disk", said.kept, file.path.stat().st_size)
            compare(f"{name}, memory", said.memory, in_a_child(lambda file=file: file.load().nearest([bytes(32)], 1)))


def read(file: Path) -> None:
    running.sight().feature.read(fetching.opened(file), "a blue vase with a dragon")


def measure_model(key: str, reads: bool = False) -> None:
    from hoardstuff import numbers  # noqa: F401  what every use needs isn't part of a model

    wanted = (fetching.readers() if reads else fetching.models())[key]
    fetching.chosen, fetching.reader = lambda: fetching.models()[key], lambda: fetching.readers()[key]
    file = fetching.fetch(time.monotonic() + 3600, wanted)
    key += " reading" if reads else ""
    if not file:
        print(f"WRONG  {key} model: {fetching.problem(wanted)}")
        wrong.append(key)
        return
    compare(f"{key} model, on the disk", wanted.needs.kept, file.stat().st_size)
    compare(f"{key} model, memory", wanted.needs.memory, in_a_child(lambda: read(file) if reads else look(file)))


def main() -> int:
    call_command("migrate", verbosity=0)
    measure_plugins()
    for key, model in fetching.models().items():
        found = whole(model.address)
        # Both halves have to be where they were: see fetching.Model.
        there = found is not None and found >= model.size + fetching.readers()[key].size
        print(f"{'fine ' if there else 'WRONG'}  {key} model is still there")
        if not there:
            wrong.append(key)
    for key in fetching.models() if "all" in sys.argv else sys.argv[1:]:
        measure_model(key)
        measure_model(key, reads=True)
    if wrong:
        print("\nPut the numbers right in needs.py or a plugin.json, and the table in docs/guide/settings.md.")
    return bool(wrong)


if __name__ == "__main__":
    sys.exit(main())
