"""One word that HoardStuff can recognize in a picture."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Word:
    key: str
    also: str = ""  # other words that find it
    asks: tuple[str, ...] = ()  # what the model compares with, when the word itself doesn't say it well
    strict: float = 0  # how much surer than usual to be, or less sure
    called: str = ""  # what it is asked for, when the word alone could mean something else

    @property
    def asked(self) -> tuple[str, ...]:
        """What the model compares with a picture."""
        if self.asks:
            return self.asks
        name = self.called or self.key.lower()
        many = name.split()[-1].endswith("s") and not name.endswith(("ss", "us"))
        one = name if many else f"{'an' if name[0] in 'aeiou' else 'a'} {name}"
        return name, f"a painting of {one}", f"a photo of {one}", f"a drawing of {one}"
