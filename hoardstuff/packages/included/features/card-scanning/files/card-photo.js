// The photo of someone's own copy of a card: finds the card in it before it is sent. Where a source has a picture of
// that card, the photo is lined up with it, which works in a sleeve and on a dark table too. The outline can then be put
// right (app.js), and the server cuts the card out along it. Without this, the server looks for the card itself.
{
  const form = document.querySelector("[data-cut=card]");
  const input = form?.querySelector("[type=file]");
  const status = form?.querySelector("[data-found]");
  const [WIDE, HIGH] = [63, 88];
  const MOST = 2000; // pixels of the photo that the page shows
  const PARTS = [0.96, 0.8, 0.65, 0.5]; // of the photo that the card may fill
  const GUESSES = 24;
  let turn = 0;

  // The corners of the card in the photo, and whether that is sure.
  const find = async (photo) => {
    const { width, height } = photo;
    const most = Math.min(height, (width * HIGH) / WIDE);
    let best = { corners: null, strength: -1 };
    for (const part of PARTS) {
      const high = most * part;
      const guesses = CardPicture.look(photo, width, height, high, GUESSES, true).map(({ corners }) => corners);
      if (!guesses.length) continue;
      const [xs, ys] = [0, 1].map((axis) => guesses.flatMap((corners) => corners.map((corner) => corner[axis])));
      const [left, right, top, bottom] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
      const { picture, within, without } = CardEdition.take(photo, [[left, top], [right, top], [right, bottom], [left, bottom]]);
      if (form.dataset.published) {
        const could = guesses.map((_, guess) => ({ guess, picture: form.dataset.published }));
        const found = await CardEdition.recognize(picture, guesses.map(within), could).catch(() => null);
        if (found) return { corners: without(CardEdition.steady(picture, found.corners)), sure: true };
      }
      for (const { corners } of CardPicture.look(photo, width, height, high, 2)) {
        const sharp = CardEdition.sharpen(picture, within(corners));
        if (sharp.strength > best.strength) best = { corners: without(sharp.corners), strength: sharp.strength };
      }
      await new Promise((done) => setTimeout(done));
    }
    // One that is cut out already has no edges to find.
    if (Math.abs(width / height - WIDE / HIGH) < 0.02) return { corners: [[0, 0], [width, 0], [width, height], [0, height]], sure: false };
    return { corners: best.corners, sure: false };
  };

  const put = (corners, { width, height }) => {
    ["one", "two", "three", "four"].forEach((name, i) => {
      const [x, y] = corners[i];
      form.elements[`${name}_x`].value = Math.min(100, Math.max(0, (100 * x) / width)).toFixed(1);
      form.elements[`${name}_y`].value = Math.min(100, Math.max(0, (100 * y) / height)).toFixed(1);
    });
  };

  const show = async () => {
    const [file] = input.files;
    const mine = ++turn;
    if (!file) return;
    const button = form.querySelector(".btn.go");
    button.disabled = true;
    status.textContent = gettext("Looking for the card…");
    try {
      const photo = await createImageBitmap(file);
      const { corners, sure } = await find(photo);
      if (mine !== turn) return;
      const [x, y] = [photo.width / 4, photo.height / 6];
      put(corners ?? [[x, y], [3 * x, y], [3 * x, 5 * y], [x, 5 * y]], photo);
      const scale = Math.min(1, MOST / Math.max(photo.width, photo.height));
      const canvas = Object.assign(document.createElement("canvas"), { width: Math.round(photo.width * scale), height: Math.round(photo.height * scale) });
      canvas.getContext("2d").drawImage(photo, 0, 0, canvas.width, canvas.height);
      const area = form.querySelector(".photo");
      area.querySelector("img").src = canvas.toDataURL("image/jpeg", 0.85);
      area.hidden = false;
      status.textContent = sure
        ? gettext("The card was found. What is inside the outline is kept.")
        : gettext("Check the outline: it has to follow the edges of the card.");
    } catch (error) {
      console.warn(error); // then the server looks for it
      if (mine === turn) status.textContent = gettext("The card couldn't be found here. Your server looks for it when you keep the photo.");
    }
    if (mine === turn) button.disabled = false;
  };

  input?.addEventListener("change", show);
}
