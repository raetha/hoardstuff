// Reads barcodes, QR codes and NFC tags with a phone. The picture stays on the phone.
{
  const $ = (selector, root = document) => root.querySelector(selector);
  const finder = $("#finder");
  const opener = $("#open-camera");
  const panel = $("#camera");
  const video = $("video", panel);
  const line = $("[role=status]", panel);
  const light = $("[data-light]", panel);
  const note = $("#camera-note");
  const photo = $("#photo");
  const input = $("#scan", finder);

  // Cards have no barcode, so in their collections the camera also looks at the picture on one (cards.js).
  const cards = panel.dataset.cards;
  const HELD = 0.74; // how high the frame for a card is, as a part of what the camera shows: .camera[data-cards]
  const closest = $("[data-closest]", panel);

  const LOOK_EVERY = 120;
  const FORGET_AFTER = 3000; // how long a barcode has to be out of sight before it counts again
  // A comic has a small barcode beside the big one that says which issue it is.
  const small = "small" in panel.dataset;
  const WAIT_FOR_SMALL = 2000;
  // Labels and stickers can be QR codes, and asset tags have barcodes that no product has. A box can have those too,
  // from its maker, so they only count while there is no product's barcode or label of ours beside them.
  const oneByOne = "stream" in finder.dataset; // each answer loads below, and the camera stays open
  const labels = "labels" in panel.dataset;
  const WAIT_FOR_BETTER = 700;
  const LABEL = /\/at\/[2-9A-Z]{8}\/?$/i;
  const OPTIONS = {
    formats: ["EAN13", "EAN8", "UPCA", "UPCE", ...(labels ? ["QRCode", "MicroQRCode", "DataMatrix", "Code128", "Code39", "Codabar"] : [])], maxNumberOfSymbols: labels ? 6 : 1, eanAddOnSymbol: small ? "Read" : "Ignore",
  };

  // Browsers only hand a page the live camera over https or at localhost. Elsewhere the phone's own
  // camera app can still take a photo for it.
  const live = Boolean(navigator.mediaDevices?.getUserMedia);
  const touch = matchMedia("(any-pointer: coarse)").matches;
  const canvas = document.createElement("canvas");
  const context = canvas.getContext("2d", { willReadFrequently: true });

  let loading; // the reader, once it is wanted
  let stream;
  let session = 0; // goes up when the camera opens or closes, so that older work stops
  let waiting = false; // for the answer about the last barcode
  let last = { code: "", seen: 0 };

  const tell = (where, text) => {
    where.textContent = text;
    where.hidden = !text;
  };

  const reader = () => {
    loading ??= new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = panel.dataset.reader;
      script.onload = () => {
        const overrides = { locateFile: () => panel.dataset.wasm };
        ZXingWASM.prepareZXingModule({ overrides, fireImmediately: true }).then(() => resolve(ZXingWASM), reject);
      };
      script.onerror = reject;
      document.head.append(script);
    }).catch((error) => {
      loading = null;
      throw error;
    });
    return loading;
  };

  const read = async (source, left, top, width, height, most) => {
    const scale = Math.min(1, most / Math.max(width, height));
    canvas.width = Math.round(width * scale);
    canvas.height = Math.round(height * scale);
    context.drawImage(source, left, top, width, height, 0, 0, canvas.width, canvas.height);
    const found = await (await reader()).readBarcodes(context.getImageData(0, 0, canvas.width, canvas.height), OPTIONS);
    const whole = found.filter((one) => one.isValid && one.text.trim());
    const sure = whole.find((one) => /EAN|UPC/.test(one.format) || LABEL.test(one.text));
    return { code: (sure ?? whole[0])?.text, sure: Boolean(sure) };
  };

  // Tells the page that this can't be a title that someone typed.
  const byCamera = Object.assign(document.createElement("input"), { type: "hidden", name: "scanned", value: "1" });
  if (!("plain" in finder.dataset)) byCamera.disabled = true;

  const lookUp = (code) => {
    forgetPhoto();
    finder.dataset.scanned = "";
    pictured.remove();
    compared.remove();
    if (!byCamera.isConnected) finder.append(byCamera);
    input.value = code;
    finder.requestSubmit();
  };

  const pictured = Object.assign(document.createElement("input"), { type: "hidden", name: "picture" });
  // The card whose matches are listed. Until it is out of the frame it isn't the next one.
  let listed = null;
  const SAME = 60; // bits in which two looks at one card differ at most, nearly always
  const isListed = (guesses) => {
    if (guesses.some(({ print }) => listed.prints.some((other) => CardPicture.off(print, other) <= SAME))) return true;
    if (!listed.scan) return false;
    const { picture, within } = CardEdition.take(video, guesses[0].corners);
    return CardEdition.isThere(picture, guesses.map(({ corners }) => within(corners)), listed.scan);
  };
  const files = panel.dataset;
  const textFiles = { lib: files.textLib, worker: files.textWorker, core: files.textCore, words: files.textWords };
  const print = (...what) => CardPrint.read(...what, textFiles);
  const compared = Object.assign(document.createElement("input"), { type: "hidden", name: "closer" });

  // Which card it is, by laying what is seen beside pictures of those it could be. *all* are guesses at where its edges
  // are, more than for a first look. Its corners are places in *picture*, as they were then: the camera moves on while
  // the server answers. With *only*, just those that this lets through are tried.
  const recognize = async (all, source, only = () => true) => {
    const { picture, within } = CardEdition.take(source, around(all));
    const { near } = await ask(all.map((one) => one.print), { near: 1 });
    const found = await CardEdition.recognize(picture, all.map(({ corners }) => within(corners)), (near ?? []).filter(only));
    return found && { ...found, picture };
  };
  // Of a camera's picture the frame is enough. In a photo the card can be anywhere.
  const around = (all) => {
    const [xs, ys] = [0, 1].map((i) => all.flatMap(({ corners }) => corners.map((one) => one[i])));
    const [left, right, top, bottom] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
    return [[left, top], [right, top], [right, bottom], [left, bottom]];
  };

  // *guesses* are what cards.js makes of the card in *source*, and *found* is what recognize gave, if it did. Before its
  // matches are listed, a closer look at the whole card sorts its printings (edition.js), so that the list stays as it
  // is once it is there.
  const lookUpCard = async (guesses, source, found = null) => {
    const mine = session;
    let photo = null;
    forgetPhoto();
    const seen = guesses.map(({ print }) => print);
    const prints = found ? [found.print] : seen;
    compared.remove();
    try {
      const now = !found && source === video && CardEdition.take(source, guesses[0].corners);
      const { guess, printings, smallPrint } = await ask(prints, { printings: 1 });
      if (printings?.length) {
        const { corners } = found ?? guesses[guess];
        const { picture, within } = found ? { picture: found.picture, within: (places) => places } : now || CardEdition.take(source, corners);
        const { order, likeliest, by, foil, corners: edges } = await CardEdition.closer(picture, within(corners), printings, smallPrint, Boolean(found), print);
        compared.value = [likeliest, by, order.join(","), foil === null ? "" : Number(foil)].join(":");
        finder.append(compared);
        if (keeps?.checked) photo = await CardEdition.photoOf(picture, edges);
      }
    } catch (error) {
      console.warn(error); // then they are listed without
    }
    if (mine !== session) return;
    ownPhoto = photo;
    listed = { prints: seen, scan: found?.scan };
    finder.dataset.scanned = "";
    byCamera.remove();
    pictured.value = prints.join(".");
    finder.append(pictured);
    input.value = "";
    finder.requestSubmit();
  };

  // A photo of the very card that was scanned, for whoever wants to keep one. It goes along when one of the matches is
  // added, here or in the popup where it is checked first.
  const keeping = $("#keep-photos");
  const keeps = keeping && $("input", keeping);
  let ownPhoto = null;
  const forgetPhoto = () => {
    ownPhoto = null;
    $("#own-photo")?.remove();
  };
  if (keeps) {
    keeps.checked = localStorage.getItem("keep-photos") === "yes";
    keeps.addEventListener("change", () => {
      localStorage.setItem("keep-photos", keeps.checked ? "yes" : "no");
      if (!keeps.checked) forgetPhoto();
    });
    document.addEventListener("formdata", ({ target, formData }) => {
      if (ownPhoto && target.method === "post" && (formData.has("candidate") || formData.has("adding"))) formData.append("photo", ownPhoto, "card.jpg");
    });
    document.addEventListener("kept", forgetPhoto);
  }
  // Shows it above the matches, once they are there.
  const showPhoto = () => {
    if (!ownPhoto) return;
    const line = Object.assign(document.createElement("div"), { id: "own-photo", className: "own-photo" });
    const picture = Object.assign(document.createElement("img"), { alt: "" });
    const reading = new FileReader();
    reading.addEventListener("load", () => (picture.src = reading.result));
    reading.readAsDataURL(ownPhoto);
    const said = Object.assign(document.createElement("p"), { textContent: gettext("This photo is kept with the card you add.") });
    const without = Object.assign(document.createElement("button"), { type: "button", className: "btn", textContent: gettext("Don't keep it") });
    without.addEventListener("click", forgetPhoto);
    said.append(document.createElement("br"), without);
    line.append(picture, said);
    $("#results").prepend(line);
  };

  const ask = async (prints, more) => {
    const answer = await fetch(`${cards}?${new URLSearchParams({ picture: prints.join("."), ...more })}`, { cache: "no-store" });
    if (!answer.ok || answer.redirected) throw new Error(answer.status);
    return answer.json();
  };
  // Whether the server is sure which card this is.
  const known = async (prints) => {
    const { ready, sure } = await ask(prints);
    if (!ready) tell(line, gettext("Cards can't be recognized yet: the list of what they look like is still on its way. A barcode works."));
    else if (waitsForList) tell(line, gettext("Hold the card upright in the frame."));
    waitsForList = !ready;
    closest.disabled = !ready;
    return sure;
  };
  let waitsForList = false;
  const cardInFrame = (high, ...more) => CardPicture.look(video, video.videoWidth, video.videoHeight, high * HELD, ...more);
  const MANY = 40; // guesses that the server takes at once
  // Those in one of the last looks. What it could be changes with every look when there is no card, and pictures of all
  // that would be loaded for nothing.
  let before = [];
  const again = (near) => {
    const seen = before.some((some) => some.includes(near.print));
    looked.push(near.print);
    return seen;
  };
  let looked = [];
  const lookCloser = async (high) => {
    looked = [];
    const found = await recognize(cardInFrame(high, MANY, true), video, again);
    before = [looked, ...before].slice(0, 2);
    return found;
  };

  const close = () => {
    session++;
    for (const track of stream?.getTracks() ?? []) track.stop();
    stream = video.srcObject = null;
    waiting = false;
    panel.hidden = true;
    opener.hidden = false;
  };

  const watch = async (mine) => {
    let candidate = "";
    let bare = 0; // since when only the big barcode is seen
    let sure = false; // whether the card was recognized the last time
    let odd = 0; // since when only a code is seen that may not be the one meant
    let gone = 0; // how often in a row the listed card wasn't seen
    while (mine === session) {
      await new Promise((done) => setTimeout(done, LOOK_EVERY));
      if (mine !== session) return;
      if (waiting || !video.videoWidth) continue;
      // Only the part of the picture that is on screen: a barcode beside it isn't the one meant.
      const { videoWidth, videoHeight, clientWidth, clientHeight } = video;
      const zoom = Math.max(clientWidth / videoWidth, clientHeight / videoHeight);
      const [width, height] = [clientWidth / zoom, clientHeight / zoom];
      const { code, sure: isCode } = await read(video, (videoWidth - width) / 2, (videoHeight - height) / 2, width, height, 1280);
      if (mine !== session) return;
      const now = Date.now();
      odd = code && !isCode && code !== last.code ? odd || now : 0;
      if (odd && now - odd < WAIT_FOR_BETTER) continue;
      const alone = small && code && code !== last.code && /^(?!97[89])\d{12,13}$/.test(code);
      bare = alone ? bare || now : 0;
      if (alone && now - bare < WAIT_FOR_SMALL) {
        tell(line, gettext("If there is a small barcode beside it, keep that in the frame too."));
        continue;
      }
      if (code && code === last.code && now - last.seen < FORGET_AFTER) {
        last.seen = now;
      } else if (code && code === candidate) {
        // Read the same twice in a row, so it isn't a slip.
        last = { code, seen: now };
        waiting = true;
        navigator.vibrate?.(60);
        tell(line, oneByOne ? gettext("Got it…") : gettext("Got it. Looking it up…"));
        lookUp(code);
      }
      candidate = code ?? "";
      if (!cards || code || waiting) continue;
      const guesses = cardInFrame(height);
      if (listed) {
        gone = isListed(guesses) ? 0 : gone + 1;
        if (gone < 2) continue;
        listed = null;
        before = [];
        gone = 0;
      }
      const isSure = await known(guesses.map(({ print }) => print)).catch(() => false);
      if (mine !== session) return;
      // One that fits the picture of a card is that card. A fingerprint alone has to say so twice in a row.
      const found = waitsForList || waiting ? null : await lookCloser(height).catch((error) => console.warn(error));
      if (mine !== session) return;
      if ((found || (isSure && sure)) && !waiting) {
        waiting = true;
        navigator.vibrate?.(60);
        tell(line, gettext("Got it. Looking which printing it is…"));
        lookUpCard(guesses, video, found);
      }
      sure = isSure;
      // One that isn't recognized yet can wait a little. The server has more to do.
      await new Promise((done) => setTimeout(done, waitsForList ? 5000 : 250));
    }
  };

  const open = async () => {
    if (stream) return;
    const mine = ++session;
    tell(note, "");
    opener.hidden = true;
    panel.hidden = false;
    tell(line, gettext("Starting the camera…"));
    try {
      const [camera] = await Promise.all([
        navigator.mediaDevices.getUserMedia({
          // The small print on a card needs more of it than a barcode.
          video: { facingMode: "environment", width: { ideal: cards ? 3840 : 1920 }, height: { ideal: cards ? 2160 : 1080 } },
        }).then((given) => {
          // Closed again before the camera was allowed.
          if (mine !== session) for (const track of given.getTracks()) track.stop();
          else stream = given;
          return given;
        }),
        reader(),
      ]);
      if (mine !== session) return;
      video.srcObject = camera;
      await video.play();
      const [track] = camera.getVideoTracks();
      light.hidden = !track.getCapabilities?.().torch;
      light.setAttribute("aria-pressed", "false");
      last = { code: "", seen: 0 };
      listed = null;
      before = [];
      if (cards) CardPrint.reader(textFiles).catch(() => {}); // it takes a while to load, so it is ready when a card is
      tell(line, cards ? gettext("Hold the card upright in the frame.") : gettext("Hold a barcode in the frame."));
      panel.scrollIntoView({ block: "nearest" });
      await watch(mine);
    } catch (error) {
      if (mine !== session) return;
      close();
      tell(
        note,
        { NotAllowedError: gettext("This site isn't allowed to use the camera. You can change that in your browser's settings for this site."), NotFoundError: gettext("No camera was found."), NotReadableError: gettext("Another app is using the camera. Close it and try again.") }[error.name] ??
          gettext("The camera couldn't be started. Check your connection and try again."),
      );
    }
  };

  const readPhoto = async () => {
    const [file] = photo.files;
    photo.value = "";
    if (!file) return;
    tell(note, gettext("Reading the photo…"));
    try {
      const picture = await createImageBitmap(file);
      const { width, height } = picture;
      let code;
      // Small first, which is quick and evens out grain, then in more detail.
      for (const most of [1280, 2600]) code ||= (await read(picture, 0, 0, width, height, most)).code;
      if (!code && cards) {
        // Nobody knows how much of the photo the card fills.
        const most = Math.min(height, width * (88 / 63));
        const parts = [0.96, 0.8, 0.65, 0.5];
        let found = null;
        for (const part of parts) found ??= await recognize(CardPicture.look(picture, width, height, most * part, MANY, true), picture).catch(() => null);
        await lookUpCard(parts.flatMap((part) => CardPicture.look(picture, width, height, most * part, 2)), picture, found);
        tell(note, "");
        return;
      }
      tell(note, code ? "" : gettext("No barcode found in that photo. Fill the picture with the barcode and try again."));
      if (code) lookUp(code);
    } catch {
      tell(note, gettext("That photo couldn't be read. Try again."));
    }
  };

  opener.addEventListener("click", () => (live ? open() : photo.click()));
  photo.addEventListener("change", readPhoto);
  $("[data-close]", panel).addEventListener("click", close);
  light.addEventListener("click", async () => {
    const on = light.getAttribute("aria-pressed") !== "true";
    await stream?.getVideoTracks()[0].applyConstraints({ advanced: [{ torch: on }] });
    light.setAttribute("aria-pressed", String(on));
  });

  // For a card that isn't recognized by itself: what it looks most like.
  closest?.addEventListener("click", async () => {
    if (waiting || !video.videoWidth) return;
    waiting = true;
    const { videoWidth, videoHeight, clientWidth, clientHeight } = video;
    tell(line, gettext("Got it. Looking which printing it is…"));
    const high = clientHeight / Math.max(clientWidth / videoWidth, clientHeight / videoHeight);
    const guesses = cardInFrame(high);
    lookUpCard(guesses, video, await recognize(cardInFrame(high, MANY, true), video).catch(() => null));
  });

  // Typing, or a USB scanner, which types.
  input.addEventListener("input", () => {
    forgetPhoto();
    pictured.remove();
    compared.remove();
    delete finder.dataset.scanned;
    byCamera.remove();
  });
  finder.addEventListener("added", (event) => {
    if (!("scanned" in finder.dataset)) return;
    if (stream) {
      waiting = false;
      if (cards) backToCamera();
      tell(
        line,
        event.detail
          ? interpolate(gettext("%(title)s is added. Next one."), { title: event.detail }, true)
          : gettext("It is added. Next one."),
      );
    } else {
      opener.textContent = gettext("Scan the next one");
      opener.focus();
      opener.scrollIntoView({ block: "center" });
    }
  });
  // There is something to choose or to read, so the camera makes way for it.
  finder.addEventListener("choose", () => {
    if (!("scanned" in finder.dataset)) return;
    showPhoto();
    if (cards && stream) {
      // Cards come in stacks, so the camera stays open for the next one, and only waits until one is chosen.
      tell(line, gettext("Choose below, then go on."));
      const next = Object.assign(document.createElement("button"), { type: "button", className: "btn", textContent: gettext("Skip it and scan the next one") });
      next.addEventListener("click", () => {
        waiting = false;
        tell(line, gettext("Hold the card upright in the frame."));
        if (stream) backToCamera();
        else open();
      });
      $("#results").prepend(next);
    } else close();
    $("#results").scrollIntoView({ block: "start" });
  });
  const backToCamera = () => {
    video.play().catch(() => {}); // a phone can stop it while it is out of sight
    panel.scrollIntoView({ block: "nearest" });
  };

  // Scanning one thing after another into a place: the answers load below, and the camera stays open.
  const results = $("#results");
  let sending = false;
  const send = async (form, button) => {
    if (sending) return;
    sending = true;
    const body = new FormData(form, button);
    waiting = true;
    let kind = "problem";
    let says = "";
    try {
      const answer = await fetch(location.href, { method: "POST", body, headers: { "X-Fragment": "1" }, cache: "no-store" });
      if (!answer.ok || answer.redirected) throw new Error(answer.status);
      results.innerHTML = await answer.text();
      const told = $("[data-kind]", results);
      if (told) [kind, says] = [told.dataset.kind, $("p", told).textContent];
    } catch {
      says = gettext("That didn't work. Check your connection and try again.");
      const problem = Object.assign(document.createElement("p"), { className: "errorlist", textContent: says });
      results.prepend(problem);
    }
    sending = false;
    if (kind !== "done") navigator.vibrate?.([60, 80, 60]);
    tell(line, kind === "ask" ? gettext("Choose below, then go on.") : says);
    if (kind === "ask") results.scrollIntoView({ block: "start" });
    else goOn();
  };
  const goOn = () => {
    waiting = false;
    if (stream) panel.scrollIntoView({ block: "nearest" });
    else if ("scanned" in finder.dataset) opener.scrollIntoView({ block: "center" });
    else input.focus({ preventScroll: true });
    input.value = "";
  };
  if (oneByOne) {
    finder.addEventListener("submit", (event) => {
      event.preventDefault();
      if (input.value.trim()) send(finder);
    });
    results.addEventListener("submit", (event) => {
      event.preventDefault();
      send(event.target, event.submitter);
    });
    results.addEventListener("click", (event) => {
      if (!event.target.closest("[data-skip]")) return;
      event.preventDefault();
      $("[data-kind]", results)?.remove();
      tell(line, gettext("Hold a barcode in the frame."));
      goOn();
    });
  }

  document.addEventListener("visibilitychange", () => document.hidden && stream && close());
  addEventListener("pagehide", () => stream && close());

  // NFC tags. Only Chrome on Android lets a page read and write them; an iPhone opens the address on one by itself.
  const problemWith = (error) =>
    ({ NotAllowedError: gettext("This site isn't allowed to use NFC. You can change that in your browser's settings for this site."), NotSupportedError: gettext("This device has no NFC."), NotReadableError: gettext("NFC is turned off. Turn it on in your phone's settings and try again.") })[error.name] ??
    gettext("That didn't work. Hold the phone still on the tag and try again.");
  // An address or a text on the tag, or else the number it was made with.
  const onTag = ({ message, serialNumber }) => {
    for (const { recordType, encoding, data } of message.records) {
      if (/^(url|absolute-url|text)$/.test(recordType) && data?.byteLength) {
        const text = new TextDecoder(recordType === "text" ? encoding || "utf-8" : "utf-8").decode(data).trim();
        if (text) return text;
      }
    }
    return serialNumber;
  };
  const nfc = $("#open-nfc");
  if (nfc && window.NDEFReader) {
    nfc.hidden = false;
    nfc.addEventListener("click", async () => {
      try {
        const reader = new NDEFReader();
        reader.addEventListener("reading", (event) => {
          const code = onTag(event);
          if (!code) return tell(note, gettext("That tag is empty and has no number. Use another one."));
          if (waiting) return;
          navigator.vibrate?.(60);
          lookUp(code);
        });
        reader.addEventListener("readingerror", () => tell(note, problemWith({})));
        await reader.scan();
        nfc.disabled = true;
        tell(note, gettext("Hold the phone near a tag."));
      } catch (error) {
        tell(note, problemWith(error));
      }
    });
  }
  const writer = $("#write-nfc");
  if (writer && window.NDEFReader) {
    const said = $("#nfc-note");
    writer.hidden = false;
    writer.addEventListener("click", async () => {
      writer.disabled = true;
      tell(said, gettext("Hold the phone near an empty tag. What is on it is replaced."));
      try {
        await new NDEFReader().write({ records: [{ recordType: "url", data: writer.dataset.address }] });
        tell(said, gettext("The tag is written. Stick it on."));
      } catch (error) {
        tell(said, problemWith(error));
      }
      writer.disabled = false;
    });
  }

  const show = () => {
    opener.hidden = false;
    if (keeping) keeping.hidden = false;
    if (!live) opener.textContent = gettext("Scan with a photo");
  };
  if (touch) {
    show();
    // The page for scanning from anywhere opens the camera by itself.
    if (live && "start" in opener.dataset) open();
  }
  else if (live) {
    // On a computer, only with a webcam.
    navigator.mediaDevices.enumerateDevices().then((all) => all.some((one) => one.kind === "videoinput") && show());
  }
}
