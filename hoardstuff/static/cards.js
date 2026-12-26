// Finds a card in a picture, and works out a fingerprint of what it looks like. The server compares that with
// those of the cards it knows, so the picture itself never leaves the phone. hoardstuff/lookup/pictures.py makes
// the same fingerprint: change both together.
const CardPicture = (() => {
  const SIDE = 32; // cells across and down a grid
  const WIDE = 63 / 88; // what a card is wide for its height
  const ROOM = 0.17; // how far an edge may be from the frame, as a part of the card's height
  const ACROSS = 200; // pixels a card is made wide before looking for its edges

  // Where the line from a to b (as distances from the start of the band, at both ends) has the most contrast.
  // *at* gives how much light changes across the side, for a place along it and a distance into the band.
  const linesIn = (at, along, deep) => {
    const found = [];
    const steps = 48;
    const lean = Math.round(along * 0.14);
    for (let a = 0; a < deep; a++) {
      for (let b = Math.max(0, a - lean); b < Math.min(deep, a + lean + 1); b++) {
        let sum = 0;
        for (let i = 0; i < steps; i++) {
          const part = (i + 0.5) / steps;
          // The corners are round, so the ends say little.
          sum += Math.min(40, at(Math.round((0.06 + 0.88 * part) * along), Math.round(a + (b - a) * part)));
        }
        found.push([sum / steps, a, b]);
      }
    }
    found.sort((one, other) => other[0] - one[0]);
    const kept = [];
    for (const line of found) {
      if (kept.every(([, a, b]) => Math.abs(a - line[1]) + Math.abs(b - line[2]) > 7)) kept.push(line);
      if (kept.length === 4) break;
    }
    return kept;
  };

  const crossing = ([p, q], [r, s]) => {
    const [x1, y1, x2, y2, x3, y3, x4, y4] = [...p, ...q, ...r, ...s];
    const under = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4);
    const [one, two] = [x1 * y2 - y1 * x2, x3 * y4 - y3 * x4];
    return [(one * (x3 - x4) - (x1 - x2) * two) / under, (one * (y3 - y4) - (y1 - y2) * two) / under];
  };

  // The places in the picture for places in a card, as parts of its width and height, from its corners: the usual
  // projection of a square.
  const placing = ([[x0, y0], [x1, y1], [x2, y2], [x3, y3]]) => {
    const [dx1, dx2, dx3] = [x1 - x2, x3 - x2, x0 - x1 + x2 - x3];
    const [dy1, dy2, dy3] = [y1 - y2, y3 - y2, y0 - y1 + y2 - y3];
    const under = dx1 * dy2 - dx2 * dy1;
    const g = (dx3 * dy2 - dx2 * dy3) / under;
    const h = (dx1 * dy3 - dx3 * dy1) / under;
    const [a, b, d, e] = [x1 - x0 + g * x1, x3 - x0 + h * x3, y1 - y0 + g * y1, y3 - y0 + h * y3];
    return (u, v) => {
      const w = g * u + h * v + 1;
      return [(a * u + b * v + x0) / w, (d * u + e * v + y0) / w];
    };
  };

  // The light and the two colours of each cell of a card.
  const gridsOf = ({ data, width, height }, corners) => {
    const place = placing(corners);
    const grids = [0, 1, 2].map(() => new Float32Array(SIDE * SIDE));
    const fine = 5;
    for (let row = 0; row < SIDE; row++) {
      for (let column = 0; column < SIDE; column++) {
        let [red, green, blue] = [0, 0, 0];
        for (let i = 0; i < fine * fine; i++) {
          const u = (column + ((i % fine) + 0.5) / fine) / SIDE;
          const v = (row + (Math.floor(i / fine) + 0.5) / fine) / SIDE;
          const [x, y] = place(u, v);
          const at = 4 * (Math.min(height - 1, Math.max(0, Math.round(y))) * width + Math.min(width - 1, Math.max(0, Math.round(x))));
          red += data[at];
          green += data[at + 1];
          blue += data[at + 2];
        }
        const [r, g, b] = [red, green, blue].map((sum) => sum / (fine * fine));
        const cell = row * SIDE + column;
        const light = 0.299 * r + 0.587 * g + 0.114 * b;
        grids[0][cell] = light;
        grids[1][cell] = b - light;
        grids[2][cell] = r - light;
      }
    }
    return grids;
  };

  // How strongly the grid goes up and down, in waves that get finer: which of them lie above and which below zero
  // stays much the same in another light, a little askew or out of focus.
  const wave = Array.from({ length: SIDE * SIDE }, (_, i) => Math.cos((Math.PI * (2 * (i % SIDE) + 1) * Math.floor(i / SIDE)) / (2 * SIDE)));
  const COARSEST = [];
  for (let down = 0; down < SIDE; down++) for (let across = 0; across < SIDE; across++) COARSEST.push([3 * down + 4 * across, down, across]);
  COARSEST.sort((one, other) => one[0] - other[0] || one[1] - other[1]);
  COARSEST.shift(); // how light it is as a whole
  const BITS = [128, 64, 64]; // of the light and of the two colours

  const fingerprint = (grids) => {
    const bits = [];
    grids.forEach((grid, which) => {
      for (const [, down, across] of COARSEST.slice(0, BITS[which])) {
        let sum = 0;
        for (let row = 0; row < SIDE; row++) {
          let part = 0;
          for (let column = 0; column < SIDE; column++) part += grid[row * SIDE + column] * wave[across * SIDE + column];
          sum += part * wave[down * SIDE + row];
        }
        bits.push(sum > 0 ? 1 : 0);
      }
    });
    let hex = "";
    for (let i = 0; i < bits.length; i += 4) hex += (8 * bits[i] + 4 * bits[i + 1] + 2 * bits[i + 2] + bits[i + 3]).toString(16);
    return hex;
  };

  // *picture* is what the canvas gives, with the frame someone held the card in at left, top, wide, high.
  // Gives a few guesses at where the card is, the likeliest first.
  const cornersIn = (picture, frame) => {
    const { data, width, height } = picture;
    const light = new Float32Array(width * height);
    for (let i = 0; i < light.length; i++) light[i] = 0.299 * data[4 * i] + 0.587 * data[4 * i + 1] + 0.114 * data[4 * i + 2];
    const seen = (x, y) => light[Math.min(height - 1, Math.max(0, y)) * width + Math.min(width - 1, Math.max(0, x))];
    // Over a few pixels, so that a line in the table's wood counts for less than a whole edge.
    const sideways = (x, y) => Math.abs(seen(x + 1, y) + seen(x + 2, y) - seen(x - 1, y) - seen(x - 2, y)) / 2;
    const upward = (x, y) => Math.abs(seen(x, y + 1) + seen(x, y + 2) - seen(x, y - 1) - seen(x, y - 2)) / 2;
    const band = Math.round(frame.high * ROOM);
    const [left, top] = [Math.round(frame.left), Math.round(frame.top)];
    const [right, bottom] = [Math.round(frame.left + frame.wide), Math.round(frame.top + frame.high)];
    const [wide, high] = [right - left, bottom - top];
    const deep = 2 * band;
    const lefts = linesIn((i, d) => sideways(left - band + d, top + i), high, deep);
    const rights = linesIn((i, d) => sideways(right - band + d, top + i), high, deep);
    const tops = linesIn((i, d) => upward(left + i, top - band + d), wide, deep);
    const bottoms = linesIn((i, d) => upward(left + i, bottom - band + d), wide, deep);
    const guesses = [];
    for (const l of lefts) for (const r of rights) for (const t of tops) for (const b of bottoms) {
      const sides = [
        [[left - band + l[1], top], [left - band + l[2], bottom]],
        [[right - band + r[1], top], [right - band + r[2], bottom]],
        [[left, top - band + t[1]], [right, top - band + t[2]]],
        [[left, bottom - band + b[1]], [right, bottom - band + b[2]]],
      ];
      const corners = [crossing(sides[0], sides[2]), crossing(sides[1], sides[2]), crossing(sides[1], sides[3]), crossing(sides[0], sides[3])];
      const far = (one, other) => Math.hypot(corners[one][0] - corners[other][0], corners[one][1] - corners[other][1]);
      const [above, below, before, after] = [far(0, 1), far(3, 2), far(0, 3), far(1, 2)];
      const shape = (above + below) / (before + after) / WIDE;
      const off = Math.abs(Math.log(shape)) + 0.5 * (Math.abs(Math.log(above / below)) + Math.abs(Math.log(before / after)));
      // A card's own frame is a card's shape too, so of two that fit, the larger one is the likelier.
      const size = (above + below) / 2 / wide;
      const strength = Math.min(l[0], 25) + Math.min(r[0], 25) + Math.min(t[0], 25) + Math.min(b[0], 25);
      guesses.push({ corners, score: strength / 100 - 3 * off + 0.8 * size });
    }
    return guesses.sort((one, other) => other.score - one.score);
  };

  // A black card on a dark table shows its frame instead of its edge, and a sleeve or a holder shows its own. So these
  // are the same guesses, and what the card's edges would be then: how much further in each side is, in millimetres,
  // from the left clockwise.
  const MEANT = [
    [0, 0, 0, 0], [-2.8, -2.8, -2.8, -2.8], [2, 2, 2, 2], [2, 4, 2, 2], [0, 5, 0, -5],
    [0, -5, 0, 5], [4, 0, -4, 0], [-4, 0, 4, 0], [0, 3, 0, 0], [0, 0, 0, 3],
  ];
  const APART = 2; // millimetres. Two guesses nearer than this give about the same fingerprint
  const wider = (guesses, high, most) => {
    const all = guesses.flatMap(({ corners, score }) => {
      const place = placing(corners);
      return MEANT.map(([left, top, right, bottom], i) => {
        const [l, t, r, b] = [left / 63, top / 88, 1 - right / 63, 1 - bottom / 88];
        return { corners: [place(l, t), place(r, t), place(r, b), place(l, b)], score: score - 0.02 * i };
      });
    }).sort((one, other) => other.score - one.score);
    const kept = [];
    for (const one of all) {
      const near = ({ corners }) => corners.every(([x, y], i) => Math.hypot(x - one.corners[i][0], y - one.corners[i][1]) <= (APART * high) / 88);
      if (!kept.some(near)) kept.push(one);
      if (kept.length === most) break;
    }
    return kept;
  };

  // Without a page there are the numbers only, for the tests.
  const canvas = typeof document === "undefined" ? null : document.createElement("canvas");
  const context = canvas?.getContext("2d", { willReadFrequently: true });

  // The card that someone holds in a frame of this height, around the middle of the picture: its fingerprint and its
  // corners, for the *most* likely places of its edges, the likeliest first. With *all*, also for those of a card whose
  // own edges can't be seen.
  const look = (source, width, height, high, most = 4, all = false) => {
    const scale = ACROSS / (high * WIDE);
    const frame = { wide: ACROSS, high: ACROSS / WIDE };
    const room = Math.ceil(frame.high * (ROOM + 0.03));
    canvas.width = Math.round(frame.wide) + 2 * room;
    canvas.height = Math.round(frame.high) + 2 * room;
    frame.left = (canvas.width - frame.wide) / 2;
    frame.top = (canvas.height - frame.high) / 2;
    const [left, top] = [canvas.width / 2 - (width / 2) * scale, canvas.height / 2 - (height / 2) * scale];
    context.drawImage(source, left, top, width * scale, height * scale);
    const picture = context.getImageData(0, 0, canvas.width, canvas.height);
    const guesses = cornersIn(picture, frame);
    return (all ? wider(guesses, frame.high, most) : guesses.slice(0, most)).map(({ corners }) => ({
      print: fingerprint(gridsOf(picture, corners)),
      corners: corners.map(([x, y]) => [(x - left) / scale, (y - top) / scale]),
    }));
  };

  // In how many bits two fingerprints differ.
  const off = (one, other) => {
    let sum = 0;
    for (let i = 0; i < one.length; i += 8) {
      for (let bits = parseInt(one.slice(i, i + 8), 16) ^ parseInt(other.slice(i, i + 8), 16); bits; bits &= bits - 1) sum++;
    }
    return sum;
  };

  return { cornersIn, crossing, fingerprint, gridsOf, look, off, placing, wider };
})();
if (typeof module !== "undefined") module.exports = CardPicture;
