// A closer look at a card that was recognized, for what tells its printings apart: its border, its corners, the edge of
// its frame, its set's sign and the small print. All of it stays on the phone, and only what was found is sent.
const CardEdition = (() => {
  const [WIDE, HIGH] = [63, 88]; // of a card, in millimetres. Everything below is in those

  const crossing = ([p, q], [r, s]) => {
    const [x1, y1, x2, y2, x3, y3, x4, y4] = [...p, ...q, ...r, ...s];
    const under = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4);
    const [one, two] = [x1 * y2 - y1 * x2, x3 * y4 - y3 * x4];
    return [(one * (x3 - x4) - (x1 - x2) * two) / under, (one * (y3 - y4) - (y1 - y2) * two) / under];
  };

  // Where a place on the card, in millimetres from its top left corner, is in the picture.
  const placing = ([[x0, y0], [x1, y1], [x2, y2], [x3, y3]]) => {
    const [dx1, dx2, dx3] = [x1 - x2, x3 - x2, x0 - x1 + x2 - x3];
    const [dy1, dy2, dy3] = [y1 - y2, y3 - y2, y0 - y1 + y2 - y3];
    const under = dx1 * dy2 - dx2 * dy1;
    const g = (dx3 * dy2 - dx2 * dy3) / under;
    const h = (dx1 * dy3 - dx3 * dy1) / under;
    const [a, b, d, e] = [x1 - x0 + g * x1, x3 - x0 + h * x3, y1 - y0 + g * y1, y3 - y0 + h * y3];
    return (across, down) => {
      const [u, v] = [across / WIDE, down / HIGH];
      const w = g * u + h * v + 1;
      return [(a * u + b * v + x0) / w, (d * u + e * v + y0) / w];
    };
  };

  // A part of the card, straightened: *wide* by *high* cells of red, green and blue, each the middle of its pixels.
  const cut = ({ data, width, height }, place, left, top, right, bottom, wide, high) => {
    const out = new Float32Array(wide * high * 3);
    const [x0, y0] = place(left, top);
    const [x1, y1] = place(right, bottom);
    const fine = Math.min(4, Math.max(1, Math.round(Math.max(Math.abs(x1 - x0) / wide, Math.abs(y1 - y0) / high))));
    for (let row = 0; row < high; row++) for (let column = 0; column < wide; column++) {
      const cell = 3 * (row * wide + column);
      for (let i = 0; i < fine * fine; i++) {
        const [x, y] = place(left + ((right - left) * (column + ((i % fine) + 0.5) / fine)) / wide, top + ((bottom - top) * (row + (Math.floor(i / fine) + 0.5) / fine)) / high);
        const [px, py] = [Math.min(width - 1.001, Math.max(0, x)), Math.min(height - 1.001, Math.max(0, y))];
        const [ix, iy] = [Math.floor(px), Math.floor(py)];
        const [fx, fy] = [px - ix, py - iy];
        const at = 4 * (iy * width + ix);
        for (let c = 0; c < 3; c++) {
          const above = data[at + c] * (1 - fx) + data[at + 4 + c] * fx;
          const below = data[at + 4 * width + c] * (1 - fx) + data[at + 4 * width + 4 + c] * fx;
          out[cell + c] += (above * (1 - fy) + below * fy) / (fine * fine);
        }
      }
    }
    return out;
  };

  const lightOf = (cells) => {
    const light = new Float32Array(cells.length / 3);
    for (let i = 0; i < light.length; i++) light[i] = 0.299 * cells[3 * i] + 0.587 * cells[3 * i + 1] + 0.114 * cells[3 * i + 2];
    return light;
  };

  // The corners again, to a fraction of a millimetre. A side is where most changes across it, near where it was seen.
  const sharpen = (picture, corners) => {
    const NEAR = 1.6;
    const CELL = 8; // to a millimetre, across the side
    const place = placing(corners);
    const deep = Math.round(2 * NEAR * CELL);
    const along = 64;
    const sides = [
      [(i, d) => [(WIDE * i) / along, d], WIDE], [(i, d) => [WIDE - d, (HIGH * i) / along], HIGH],
      [(i, d) => [(WIDE * i) / along, HIGH - d], WIDE], [(i, d) => [d, (HIGH * i) / along], HIGH],
    ].map(([where]) => {
      // How much the colour changes at each depth, for places along the side. The round corners are left out.
      const change = [];
      for (let i = 6; i <= along - 6; i++) {
        const line = [];
        for (let d = -1; d <= deep; d++) {
          const [x, y] = place(...where(i, -NEAR + (d + 0.5) / CELL));
          const at = 4 * (Math.min(picture.height - 1, Math.max(0, Math.round(y))) * picture.width + Math.min(picture.width - 1, Math.max(0, Math.round(x))));
          line.push([picture.data[at], picture.data[at + 1], picture.data[at + 2]]);
        }
        change.push(line.slice(0, -1).map((one, d) => Math.min(60, Math.abs(one[0] - line[d + 1][0]) + Math.abs(one[1] - line[d + 1][1]) + Math.abs(one[2] - line[d + 1][2]))));
      }
      let best = [-1, 0, 0];
      const lean = Math.round(1.2 * CELL);
      for (let a = 0; a < deep; a++) for (let b = Math.max(0, a - lean); b < Math.min(deep, a + lean + 1); b++) {
        let sum = 0;
        for (let i = 0; i < change.length; i++) {
          const d = a + ((b - a) * (i + 6)) / along;
          const low = Math.floor(d);
          sum += change[i][low] * (1 - d + low) + (change[i][low + 1] ?? 0) * (d - low);
        }
        // The outer one of two lines that are about as strong: inside it is the card's own border.
        sum *= 1 - 0.004 * (a + b) / 2;
        if (sum > best[0]) best = [sum, a, b];
      }
      const [, a, b] = best;
      return { line: [place(...where(0, -NEAR + (a + 0.5) / CELL)), place(...where(along, -NEAR + (b + 0.5) / CELL))], strength: best[0] / change.length };
    });
    const [top, right, bottom, left] = sides;
    const found = [crossing(left.line, top.line), crossing(right.line, top.line), crossing(right.line, bottom.line), crossing(left.line, bottom.line)];
    return { corners: found, strength: Math.min(...sides.map((side) => side.strength)) };
  };

  const middle = (values) => [...values].sort((one, other) => one - other)[values.length >> 1];

  // ---- numbers for the small network that tells the early sets apart

  const CORNER = 20;
  const DEEP = 64;
  const STRIP = [48, 8];
  const NAME = [40, 6];
  const features = (picture, corners) => {
    const place = placing(corners);
    const out = [];
    // The border's colour, at the middle of each side, beside how dark and light the card gets.
    const bands = [[12, 0.8, 51, 2], [12, 86, 51, 87.2], [0.8, 15, 2, 73], [61, 15, 62.2, 73]].map(([l, t, r, b]) => cut(picture, place, l, t, r, b, r - l > 5 ? 24 : 3, r - l > 5 ? 3 : 24));
    const border = [0, 1, 2].map((c) => middle(bands.flatMap((band) => Array.from({ length: band.length / 3 }, (_, i) => band[3 * i + c]))));
    const small = lightOf(cut(picture, place, 1, 1, 62, 87, 30, 42)).sort();
    const [dark, bright] = [small[Math.floor(small.length * 0.04)], small[Math.floor(small.length * 0.96)]];
    const range = Math.max(20, bright - dark);
    out.push(...border.map((one) => (one - dark) / range));
    // The corners, folded onto each other: how much each cell is like what lies beside the card, and not its border.
    const folded = new Float32Array(CORNER * CORNER);
    let weights = 1e-3;
    const reach = 5.2;
    for (const [flipX, flipY] of [[0, 0], [1, 0], [1, 1], [0, 1]]) {
      const turned = (x, y) => place(flipX ? WIDE - x : x, flipY ? HIGH - y : y);
      const cells = cut(picture, turned, -0.7, -0.7, reach, reach, CORNER, CORNER);
      const beside = [cut(picture, turned, -1.3, 4, -0.5, 14, 2, 20), cut(picture, turned, 4, -1.3, 14, -0.5, 20, 2)];
      const own = [cut(picture, turned, 0.7, 6, 1.9, 14, 3, 20), cut(picture, turned, 6, 0.7, 14, 1.9, 20, 3)];
      const colour = (parts) => [0, 1, 2].map((c) => middle(parts.flatMap((part) => Array.from({ length: part.length / 3 }, (_, i) => part[3 * i + c]))));
      const [outside, inside] = [colour(beside), colour(own)];
      const apart = outside.map((one, c) => one - inside[c]);
      const size = apart.reduce((sum, one) => sum + one * one, 0);
      const weight = Math.min(1, size / 2500);
      weights += weight;
      for (let i = 0; i < folded.length; i++) {
        const like = apart.reduce((sum, one, c) => sum + one * (cells[3 * i + c] - inside[c]), 0) / (size + 100);
        folded[i] += weight * Math.min(1.5, Math.max(-0.5, like));
      }
    }
    for (const one of folded) out.push(one / weights);
    out.push(weights / 4);
    // From the border inwards, over the middle of each side: the edge of the frame.
    for (const [where, long] of [[(d, i) => place(i, d), WIDE], [(d, i) => place(i, HIGH - d), WIDE], [(d, i) => place(d, i), HIGH], [(d, i) => place(WIDE - d, i), HIGH]]) {
      const cells = cut(picture, where, 1, long * 0.2, 9, long * 0.8, DEEP, 40);
      for (let d = 0; d < DEEP; d++) {
        let [light, warm] = [0, 0];
        for (let i = 0; i < 40; i++) {
          const [r, g, b] = [cells[3 * (i * DEEP + d)], cells[3 * (i * DEEP + d) + 1], cells[3 * (i * DEEP + d) + 2]];
          light += 0.299 * r + 0.587 * g + 0.114 * b;
          warm += r - b;
        }
        out.push((light / 40 - dark) / range, warm / 40 / range);
      }
    }
    // How much there is to read in each line at the bottom, and at the top.
    for (const [top, bottom, [high, wide]] of [[77.5, 86, STRIP], [2, 9, NAME]]) {
      const fine = 24;
      const light = lightOf(cut(picture, place, 3, top, 60, bottom, wide * fine, high));
      for (let row = 0; row < high; row++) for (let block = 0; block < wide; block++) {
        let sum = 0;
        for (let i = 1; i < fine; i++) sum += Math.abs(light[row * wide * fine + block * fine + i] - light[row * wide * fine + block * fine + i - 1]);
        out.push((4 * sum) / fine / range);
      }
    }
    return Float32Array.from(out);
  };

  return { cut, features, lightOf, placing, sharpen };
})();
if (typeof module !== "undefined") module.exports = CardEdition;
