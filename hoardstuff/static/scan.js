// Reads barcodes with a phone's camera. The picture stays on the phone.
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
  const input = $("input[name=q]", finder);

  const LOOK_EVERY = 120;
  const FORGET_AFTER = 3000; // how long a barcode has to be out of sight before it counts again
  // A comic has a small barcode beside the big one that says which issue it is.
  const small = "small" in panel.dataset;
  const WAIT_FOR_SMALL = 2000;
  // The label of a place is a QR code. Others, such as a publisher's, are passed over for the barcode beside them.
  const labels = "labels" in panel.dataset;
  const LABEL = /\/at\/[2-9A-Z]{8}\/?$/i;
  const OPTIONS = {
    formats: ["EAN13", "EAN8", "UPCA", "UPCE", ...(labels ? ["QRCode"] : [])], maxNumberOfSymbols: labels ? 6 : 1, eanAddOnSymbol: small ? "Read" : "Ignore",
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
    return found.find((one) => one.isValid && (!/QR/.test(one.format) || LABEL.test(one.text)))?.text;
  };

  const lookUp = (code) => {
    finder.dataset.scanned = "";
    input.value = code;
    finder.requestSubmit();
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
    while (mine === session) {
      await new Promise((done) => setTimeout(done, LOOK_EVERY));
      if (mine !== session) return;
      if (waiting || !video.videoWidth) continue;
      // Only the part of the picture that is on screen: a barcode beside it isn't the one meant.
      const { videoWidth, videoHeight, clientWidth, clientHeight } = video;
      const zoom = Math.max(clientWidth / videoWidth, clientHeight / videoHeight);
      const [width, height] = [clientWidth / zoom, clientHeight / zoom];
      const code = await read(video, (videoWidth - width) / 2, (videoHeight - height) / 2, width, height, 1280);
      if (mine !== session) return;
      const now = Date.now();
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
        tell(line, gettext("Got it. Looking it up…"));
        lookUp(code);
      }
      candidate = code ?? "";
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
          video: { facingMode: "environment", width: { ideal: 1920 }, height: { ideal: 1080 } },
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
      tell(line, gettext("Hold a barcode in the frame."));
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
      for (const most of [1280, 2600]) code ||= await read(picture, 0, 0, width, height, most);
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

  // Typing, or a USB scanner, which types.
  input.addEventListener("input", () => delete finder.dataset.scanned);
  finder.addEventListener("added", (event) => {
    if (!("scanned" in finder.dataset)) return;
    if (stream) {
      waiting = false;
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
    close();
    $("#results").scrollIntoView({ block: "start" });
  });
  document.addEventListener("visibilitychange", () => document.hidden && stream && close());
  addEventListener("pagehide", () => stream && close());

  const show = () => {
    opener.hidden = false;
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
