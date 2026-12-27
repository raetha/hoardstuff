"""The half of the model that reads: it turns a phrase into numbers that lie close to those of pictures that fit it.

It first splits the phrase into pieces that it knows, 256,000 of them, as Google's SentencePiece would: it starts with
single letters and keeps joining the two neighbours that make the best known piece. They stand in the model's file in
the order of the alphabet, so that one is found without reading them all into memory."""

from hoardstuff.plugins.features import np

from .model import Half, unit

LONGEST = 64  # pieces. The last one is always the end, and it wants the rest filled up
END = 1


# ---- the pieces, from Google's file to ours


def _number(raw: bytes, at: int) -> tuple[int, int]:
    found = shift = 0
    while True:
        byte = raw[at]
        at += 1
        found |= (byte & 127) << shift
        shift += 7
        if byte < 128:
            return found, at


def _fields(raw: bytes):
    """The parts of a protocol buffer, each as its number and what is in it."""
    at = 0
    while at < len(raw):
        tag, at = _number(raw, at)
        if tag & 7 == 0:
            found, at = _number(raw, at)
        elif tag & 7 == 2:
            size, at = _number(raw, at)
            found, at = raw[at : at + size], at + size
        elif tag & 7 == 5:
            found, at = raw[at : at + 4], at + 4
        else:
            raise ValueError("not the pieces it should be")
        yield tag >> 3, found


def pieces_of(raw: bytes) -> dict:
    """The arrays for model.convert(), from a file of SentencePiece."""
    listed = []
    for field, found in _fields(raw):
        if field == 1:
            piece = dict(_fields(found))
            listed.append((piece[1], len(listed), float(np.frombuffer(piece.get(2, bytes(4)), "<f4")[0])))
    listed.sort()
    ends = np.cumsum([len(piece) for piece, _number, _score in listed])
    return {
        "pieces/text": np.frombuffer(b"".join(piece for piece, _number, _score in listed), np.uint8),
        "pieces/ends": ends.astype("<u4"),
        "pieces/numbers": np.array([number for _piece, number, _score in listed], "<u4"),
        "pieces/scores": np.array([score for _piece, _number, score in listed], "<f4"),
    }


# ---- reading


class Read(Half):
    def _find(self, piece: str) -> tuple[int, float] | None:
        """The number of a piece and how good it is."""
        if piece in self.found:
            return self.found[piece]
        wanted, low, high = piece.encode(), 0, len(self.ends)
        while low < high:
            middle = (low + high) // 2
            if bytes(self.text[self.ends[middle - 1] if middle else 0 : self.ends[middle]]) < wanted:
                low = middle + 1
            else:
                high = middle
        there = low < len(self.ends) and bytes(self.text[self.ends[low - 1] if low else 0 : self.ends[low]]) == wanted
        self.found[piece] = (int(self.numbers[low]), float(self.scores[low])) if there else None
        return self.found[piece]

    def split(self, phrase: str) -> list[int]:
        self.found = {}
        self.text, self.ends = self._get("pieces/text"), self._get("pieces/ends")
        self.numbers, self.scores = self._get("pieces/numbers"), self._get("pieces/scores")
        parts = list(phrase.replace(" ", "▁"))
        while True:
            joined = [
                (self._find(one + next_), at) for at, (one, next_) in enumerate(zip(parts, parts[1:], strict=False))
            ]
            known = [(found[1], -at) for found, at in joined if found]
            if not known:
                break
            at = -max(known)[1]
            parts[at : at + 2] = [parts[at] + parts[at + 1]]
        numbers = []
        for part in parts:
            if found := self._find(part):
                numbers.append(found[0])
            else:  # a letter it doesn't know is spelled in bytes
                numbers += [self._find(f"<0x{byte:02X}>")[0] for byte in part.encode()]
        return numbers

    def read(self, phrase: str):
        """The numbers of one phrase."""
        pieces = [*self.split(phrase)[: LONGEST - 1], *[END] * LONGEST][: LONGEST - 1] + [END]
        x = self._get("Embed_0/embedding")[pieces].astype(np.float32)
        x *= self._get("Embed_0/embedding:scale")[pieces]
        x += self._get("pos_embedding").reshape(LONGEST, -1)
        x = self._norm(self._blocks(x[None], "Encoder_0/encoderblock"), "Encoder_0/encoder_norm")
        return unit(self._dense(x[:, -1], "head"))[0]
