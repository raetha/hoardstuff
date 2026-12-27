// Reads the small print of a card on the phone: its set and number, its year, and whether it says that it is a foil.
// Nothing of it is sent, only which printings it leaves. It needs the card's corners from edition.js. *game* is what differs
// between games: SmallPrint in hoardstuff/card_games/base.py says what is in it.
const CardPrint = (() => {
  // Parts of the card, in millimetres from its top left corner, with how many cells to a millimetre. They overlap, since
  // the reader makes something else of the same words each time.
  const PARTS = [
    [[0, 77, 36, 93], 22], [[2, 79, 45, 88], 18], [[2, 80, 61, 87], 22],
    [[0, 77, 36, 93], 18], [[3, 81, 61, 86], 18], [[2, 79, 45, 88], 22],
  ];

  // ---- what the words say

  const numbersIn = (text) => {
    const found = new Set();
    text = text.replace(/(?<=\d\d)[)\]|lI!]/g, "1").replace(/(?<=\d)[oO]|\b[oO](?=\d\d)/g, "0"); // what the reader makes of some digits
    // As cards have it: 0361, 036/281 or 4/102, also with a letter after it.
    for (const [, one, of] of text.matchAll(/(?<![\d/])(\d{1,4})[a-z]?(?:\s?\/\s?(\d{2,3}))?(?![\d/])/g)) {
      if (!of && one.length < 3) continue;
      if (!of && /^(19|20)\d\d$/.test(one)) continue; // a year, nearly always
      found.add(of ? `${Number(one)}/${Number(of)}` : String(Number(one)));
    }
    return found;
  };
  const plain = (number) => {
    const [, one, of] = /^\D*0*(\d+)[^\d/]*(?:\/0*(\d+))?/.exec(number) ?? [];
    return one && { one, of };
  };
  const hasNumber = (found, number) => {
    const its = plain(number);
    return Boolean(its) && [...found].some((read) => {
      const [one, of] = read.split("/");
      return one === its.one && (!of || !its.of || of === its.of);
    });
  };
  // The last year in "© 1993-2009 Wizards", and none from a number that only looks like one.
  const yearIn = (text, since, latest) => {
    const years = [...text.matchAll(/(?<!\d)((?:19|20)\d\d)(?!\d|\s?\/)/g)].map(([, year]) => Number(year));
    return Math.max(0, ...years.filter((year) => year >= since && year <= latest)) || null;
  };

  // What is on the card itself, where that is the set, number and year of another printing.
  const matching = (pattern, text) => (pattern && new RegExp(`^(?:${pattern})$`, "i").exec(text ?? "")) || [];
  const asPrinted = (one, all, game) => {
    const [, set, number] = matching(game.copiedNumber, one.number);
    const same = (other, code, its) => other.set?.toUpperCase() === code.toUpperCase() && plain(other.number ?? "")?.one === plain(its)?.one;
    if (set) return { ...one, set, number, year: all.find((its) => same(its, set, number))?.year ?? null };
    const [, promo] = matching(game.promoSet, one.set);
    return promo && all.some((its) => its.set?.toUpperCase() === promo.toUpperCase()) ? { ...one, set: promo } : one;
  };

  // Which of the *printings* these words leave, and by what: each has an id, and what is printed on it as its set, number
  // and year. Null when they don't tell.
  const narrow = (texts, printings, game, latest = new Date().getFullYear() + 1) => {
    const all = printings.map(({ id }) => id);
    const only = (kept, by) => (kept.length && kept.length < all.length ? { kept: kept.map(({ id }) => id), by } : null);
    const count = (has) => texts.filter(has).length;
    const words = texts.map((text) => new Set(text.toUpperCase().match(/[A-Z0-9]{2,6}/g) ?? []));
    const numbers = texts.map(numbersIn);
    const seen = printings.map((one) => asPrinted(one, printings, game)).map((one) => ({
      ...one,
      sets: one.set ? words.filter((its) => its.has(one.set.toUpperCase())).length : 0,
      times: one.number ? numbers.filter((found) => hasNumber(found, one.number)).length : 0,
    }));
    const [mostSets, mostTimes] = ["sets", "times"].map((what) => Math.max(...seen.map((one) => one[what])));
    // Both are on the card since 2014. A number alone can be a slip, or how strong a creature is.
    const both = seen.filter((one) => one.times && one.times === mostTimes && one.sets === mostSets);
    if (mostTimes && (mostSets || mostTimes > 1)) {
      const found = only(both, "number");
      if (found) return found;
    }
    if (mostSets > 1) {
      const found = only(seen.filter((one) => one.sets === mostSets), "code");
      if (found) return found;
    }
    if (mostSets || mostTimes > 1) return null;
    const years = texts.map((text) => yearIn(text, game.since, latest));
    const [year, times] = [...new Set(years)].filter(Boolean).map((one) => [one, count((_text, i) => years[i] === one)]).sort((a, b) => b[1] - a[1])[0] ?? [];
    if (!(times > 1)) return null;
    // A set that comes out early in a year can have the one before on it.
    return only(seen.filter((one) => !one.year || one.year === year || one.year === year + 1), "year");
  };

  // ---- the star of a foil

  // Where a game has a star between the set and the language when a card is a foil, and a dot otherwise. The picture is
  // what edition.js wrote of that line, dark on light. True, false or null when it can't be seen.
  const FINE = 20;
  const foil = ({ data, width, height }) => {
    const seen = new Uint8Array(width * height);
    const dark = (at) => data[4 * at] < 140;
    const shapes = [];
    for (let start = 0; start < seen.length; start++) {
      if (seen[start] || !dark(start)) continue;
      const [todo, edge] = [[start], { left: width, right: 0, top: height, bottom: 0 }];
      seen[start] = 1;
      let size = 0;
      while (todo.length) {
        const at = todo.pop();
        const [x, y] = [at % width, Math.floor(at / width)];
        size++;
        Object.assign(edge, { left: Math.min(edge.left, x), right: Math.max(edge.right, x + 1), top: Math.min(edge.top, y), bottom: Math.max(edge.bottom, y + 1) });
        for (const next of [at + 1, at - 1, at + width, at - width]) {
          if (next >= 0 && next < seen.length && !seen[next] && dark(next)) {
            seen[next] = 1;
            todo.push(next);
          }
        }
      }
      if (size > 0.03 * FINE * FINE) shapes.push(Object.fromEntries(Object.entries(edge).map(([side, at]) => [side, at / FINE])));
    }
    shapes.sort((one, other) => one.left - other.left);
    const [wide, high] = [(one) => one.right - one.left, (one) => one.bottom - one.top];
    for (const first of shapes) {
      // The letters of the set, close together on one line, at the left end of it.
      const isLetter = (one) => high(one) > 0.75 && high(one) < 1.45 && wide(one) < 1.45;
      if (!isLetter(first) || first.left > 4.5) continue;
      const middle = (one) => (one.top + one.bottom) / 2;
      const line = shapes.filter((one) => one.left >= first.left && Math.abs(middle(one) - middle(first)) < 0.4);
      let last = 0;
      while (line[last + 1] && isLetter(line[last + 1]) && line[last + 1].left - line[last].right < 0.4) last++;
      const [mark, next] = [line[last + 1], line[last + 2]];
      if (last < 2 || last > 4 || !mark || !next) continue;
      const gaps = [mark.left - line[last].right, next.left - mark.right];
      const letters = line.slice(0, last + 1).map(high).sort((one, other) => one - other)[last >> 1];
      if (Math.min(...gaps) < 0.35 || Math.max(...gaps) > 1.5 || high(next) < 0.7 * letters) continue;
      if (wide(mark) < 0.55 && high(mark) < 0.55) return false;
      if (wide(mark) > 0.62 && wide(mark) < 1.15 && high(mark) > 0.5 && high(mark) < 0.95 * letters) return true;
    }
    return null;
  };

  // ---- the reader, in the page

  let starting;
  // *at* has the addresses of the files in vendor/tesseract-wasm.
  const reader = (at) => {
    starting ??= (async () => {
      const [{ OCRClient }, core, words] = await Promise.all([
        import(at.lib), ...[at.core, at.words].map((address) => fetch(address).then((answer) => (answer.ok ? answer.arrayBuffer() : Promise.reject(answer.status)))),
      ]);
      const client = new OCRClient({ workerURL: at.worker, wasmBinary: core });
      await client.loadModel(words);
      return client;
    })().catch((error) => {
      starting = null;
      throw error;
    });
    return starting;
  };

  // What the small print of the card with these *corners* in *picture* leaves of the printings, and whether it is a foil.
  const read = async (picture, corners, printings, game, at) => {
    const marked = game.foilMark ? foil(CardEdition.written(picture, corners, game.foilMark, FINE)) : null;
    if (printings.length < 2) return { left: null, foil: marked };
    const client = await reader(at);
    const texts = [];
    for (const [part, fine] of PARTS) {
      const { data, width, height } = CardEdition.written(picture, corners, part, fine);
      await client.loadImage(new ImageData(data, width, height));
      texts.push(await client.getText());
      // The number says it all. A second one makes sure.
      const left = texts.length > 1 ? narrow(texts, printings, game) : null;
      if (left?.by === "number" && left.kept.length === 1) break;
    }
    return { left: narrow(texts, printings, game), foil: marked };
  };

  return { FINE, foil, narrow, PARTS, read, reader };
})();
if (typeof module !== "undefined") module.exports = CardPrint;
