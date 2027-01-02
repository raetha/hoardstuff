"""Keywords that a model recognizes in pictures, and searching pictures for any phrase."""

from functools import cache

from hoardstuff.plugins.features import Sight

from . import things, words

ASKED = ("{}", "a painting of {}", "a photo of {}", "a drawing of {}")  # and the numbers of a phrase are these together


# What needs numpy is only read once there is something to look at: it takes memory that most workers never use.
class PictureKeywords(Sight):
    def convert(self, source, out, reads, pieces):
        from .model import convert

        if not reads:
            return convert(source, out)
        from .reading import pieces_of

        convert(source, out, "txt", pieces_of(pieces))

    def side(self, file):
        from .model import See

        return See(file).side

    def look(self, file, pictures):
        from .model import See

        return See(file).look(pictures)

    def read(self, file, phrase):
        from .model import mean
        from .reading import Read

        reads = Read(file)
        return mean([reads.read(way.replace("{}", phrase)) for way in ASKED])

    @cache  # noqa: B019  there are three models, and this is there for as long as the server runs
    def judge_of(self, name):
        from .judging import Judge

        return Judge(name, self.data)

    def fit(self, name, phrase, pictures):
        return self.judge_of(name).fit(phrase, pictures)

    def judge(self, name, numbers, words):
        return self.judge_of(name).judge(numbers, words)

    def version(self, name):
        return self.judge_of(name).version

    def words(self, groups=None):
        return words.of(groups)

    def things(self):
        return tuple(things.THINGS)

    @cache  # noqa: B019  the same
    def namer_of(self, name):
        return things.Namer(name, self.data)

    def name_thing(self, name, numbers):
        return self.namer_of(name).chances(numbers)

    def shown(self, word):
        return words.shown(word) if word in words.ALL else things.shown(word)

    def found_by(self, query):
        return words.found_by(query)
