// Recognizes the card in front of the camera. HoardStuff's scanner (static/scan.js) has the camera and the page, and
// asks this for every look that shows no barcode. What it gets back is what the card looks like, for the server to find
// it by. docs/feature-plugins.md says what each of the two gives the other.
(window.hoardstuffCameras ??= []).push(({ video, held, texts, ask, say, ready, keepsPhoto }) => {
  const MANY = 40; // guesses that the server takes at once
  const SAME = 60; // bits in which two looks at one card differ at most, nearly always
  const upright = gettext("Hold the card upright in the frame.");

  const print = (...what) => CardPrint.read(...what, texts);
  const inFrame = (high, ...more) => CardPicture.look(video, video.videoWidth, video.videoHeight, high * held, ...more);
  const askAbout = (prints, more = {}) => ask({ picture: prints.join("."), ...more });
  const pause = (time) => new Promise((done) => setTimeout(done, time));

  // The card whose matches are listed. Until it is out of the frame it isn't the next one.
  let listed = null;
  let gone = 0; // how often in a row it wasn't seen
  let sure = false; // whether a card was recognized the last time
  let waitsForList = false;
  // The fingerprints in the last looks. What it could be changes with every look when there is no card, and pictures of
  // all that would be loaded for nothing.
  let before = [];

  const isListed = (guesses) => {
    if (guesses.some(({ print }) => listed.prints.some((other) => CardPicture.off(print, other) <= SAME))) return true;
    if (!listed.scan) return false;
    const { picture, within } = CardEdition.take(video, guesses[0].corners);
    return CardEdition.isThere(picture, guesses.map(({ corners }) => within(corners)), listed.scan);
  };

  // Of a camera's picture the frame is enough. In a photo the card can be anywhere.
  const around = (all) => {
    const [xs, ys] = [0, 1].map((i) => all.flatMap(({ corners }) => corners.map((one) => one[i])));
    const [left, right, top, bottom] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
    return [[left, top], [right, top], [right, bottom], [left, bottom]];
  };
  // Which card it is, by laying what is seen beside pictures of those it could be. *all* are guesses at where its edges
  // are, more than for a first look. Its corners are places in *picture*, as they were then: the camera moves on while
  // the server answers. With *only*, just those that this lets through are tried.
  const recognize = async (all, source, only = () => true) => {
    const { picture, within } = CardEdition.take(source, around(all));
    const { near } = await askAbout(all.map((one) => one.print), { near: 1 });
    const found = await CardEdition.recognize(picture, all.map(({ corners }) => within(corners)), (near ?? []).filter(only));
    return found && { ...found, picture };
  };
  const lookCloser = async (high) => {
    const looked = [];
    const found = await recognize(inFrame(high, MANY, true), video, (near) => {
      looked.push(near.print);
      return before.some((some) => some.includes(near.print));
    });
    before = [looked, ...before].slice(0, 2);
    return found;
  };

  // What the server finds it by. *guesses* are what cards.js makes of the card in *source*, and *found* is what recognize
  // gave, if it did. Before its matches are listed, a closer look at the whole card sorts its printings (edition.js), so
  // that the list stays as it is once it is there.
  const tellApart = async (guesses, source, found = null) => {
    const seen = guesses.map(({ print }) => print);
    const prints = found ? [found.print] : seen;
    const answer = { picture: prints.join("."), closer: "", photo: null };
    try {
      const now = !found && source === video && CardEdition.take(source, guesses[0].corners);
      const { guess, printings, smallPrint } = await askAbout(prints, { printings: 1 });
      if (printings?.length) {
        const { corners } = found ?? guesses[guess];
        const { picture, within } = found ? { picture: found.picture, within: (places) => places } : now || CardEdition.take(source, corners);
        const { order, likeliest, by, foil, corners: edges } = await CardEdition.closer(picture, within(corners), printings, smallPrint, Boolean(found), print);
        answer.closer = [likeliest, by, order.join(","), foil === null ? "" : Number(foil)].join(":");
        if (keepsPhoto()) answer.photo = await CardEdition.photoOf(picture, edges);
      }
    } catch (error) {
      console.warn(error); // then they are listed without
    }
    listed = { prints: seen, scan: found?.scan };
    return answer;
  };

  // Whether the server is sure which card this is.
  const known = async (prints) => {
    const answer = await askAbout(prints);
    if (!answer.ready) say(gettext("Cards can't be recognized yet: the list of what they look like is still on its way. A barcode works."));
    else if (waitsForList) say(upright);
    waitsForList = !answer.ready;
    ready(answer.ready);
    return answer.sure;
  };

  return {
    hint: upright,
    looking: gettext("Got it. Looking which printing it is…"),

    opened() {
      listed = null;
      before = [];
      gone = 0;
      sure = false;
      CardPrint.reader(texts).catch(() => {}); // it takes a while to load, so it is ready when a card is
    },

    async look(high, goesOn) {
      const guesses = inFrame(high);
      if (listed) {
        gone = isListed(guesses) ? 0 : gone + 1;
        if (gone < 2) return null;
        listed = null;
        before = [];
        gone = 0;
      }
      const isSure = await known(guesses.map(({ print }) => print)).catch(() => false);
      // One that fits the picture of a card is that card. A fingerprint alone has to say so twice in a row.
      const found = waitsForList || !goesOn() ? null : await lookCloser(high).catch((error) => console.warn(error));
      const isIt = found || (isSure && sure);
      sure = isSure;
      if (isIt) return () => tellApart(guesses, video, found);
      // One that isn't recognized yet can wait a little. The server has more to do.
      await pause(waitsForList ? 5000 : 250);
      return null;
    },

    // For a card that isn't recognized by itself: what it looks most like.
    async closest(high) {
      const guesses = inFrame(high);
      return tellApart(guesses, video, await recognize(inFrame(high, MANY, true), video).catch(() => null));
    },

    async photo(picture) {
      const { width, height } = picture;
      // Nobody knows how much of the photo the card fills.
      const most = Math.min(height, width * (88 / 63));
      const parts = [0.96, 0.8, 0.65, 0.5];
      let found = null;
      for (const part of parts) found ??= await recognize(CardPicture.look(picture, width, height, most * part, MANY, true), picture).catch(() => null);
      return tellApart(parts.flatMap((part) => CardPicture.look(picture, width, height, most * part, 2)), picture, found);
    },
  };
});
