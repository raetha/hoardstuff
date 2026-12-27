// Small helpers for pages that also work without them.

// What the scripts say, in English. The page loads a translation, if there is one, before this file.
window.gettext ??= (words) => words;
window.ngettext ??= (one, several, count) => (count === 1 ? one : several);
window.interpolate ??= (words, values) => words.replace(/%\((\w+)\)s/g, (match, name) => String(values[name]));
{
  const $ = (selector, root = document) => root.querySelector(selector);

  // What a screen reader is told when the page changes without being loaded. Nobody sees it, so it is for what the eye
  // gets from the page itself. With an open popup only what is in that counts for one.
  let told = 0;
  window.speak = (text) => {
    const root = [...document.querySelectorAll("dialog[open]")].at(-1) ?? document.body;
    let place = $(":scope > .hide[data-voice]", root);
    if (!place) {
      place = Object.assign(document.createElement("p"), { className: "hide" });
      place.dataset.voice = "";
      place.setAttribute("role", "status");
      root.append(place);
    }
    // Emptied first, or the same words twice are only said once. Later gone, so that nobody comes across it.
    clearTimeout(told);
    place.textContent = "";
    told = setTimeout(() => {
      place.textContent = text.replace(/\s+/g, " ").trim();
      told = setTimeout(() => (place.textContent = ""), 10000);
    }, 100);
  };
  const sentence = ({ textContent }) => textContent.trim().replace(/[^.!?…]$/, "$&.");
  const wordsOf = (element) => {
    const copy = element.cloneNode(true);
    for (const one of copy.querySelectorAll("form, template, [aria-hidden=true]")) one.remove();
    return copy.textContent;
  };

  // A page that comes back with what is wrong starts at the first field to change, and one with something to say has it
  // read out: of what is there from the start, a screen reader only notices role=alert by itself.
  {
    const wrong = [...document.querySelectorAll("main [aria-invalid=true]")].find((field) => field.checkVisibility());
    if (wrong) {
      document.title = interpolate(gettext("Not saved: %(title)s"), { title: document.title }, true);
      wrong.focus();
    }
    const said = [...document.querySelectorAll(".notes, .errorlist.nonfield, [data-heard]")].filter((one) => one.checkVisibility() && one.textContent.trim());
    const outer = said.filter((one) => !said.some((other) => other !== one && other.contains(one)));
    if (outer.length) setTimeout(() => speak(outer.map(wordsOf).join(" ")), 700);
  }

  // Menus close when you click elsewhere.
  document.addEventListener("click", (event) => {
    for (const menu of document.querySelectorAll("details.menu[open]")) {
      if (!menu.contains(event.target)) menu.open = false;
    }
  });

  document.addEventListener("keydown", (event) => {
    const menu = event.key === "Escape" && event.target.closest("details.menu[open]");
    if (!menu) return;
    menu.open = false;
    $("summary", menu).focus();
  });

  // The picture of something that was found, as large as the screen, to hold beside one's own.
  document.addEventListener("click", (event) => {
    const link = event.target.closest?.("a[data-larger]");
    if (!link || event.ctrlKey || event.metaKey || event.shiftKey) return;
    event.preventDefault();
    const dialog = Object.assign(document.createElement("dialog"), { className: "larger" });
    dialog.setAttribute("aria-label", link.getAttribute("aria-label"));
    const shut = Object.assign(document.createElement("button"), { type: "button", className: "shut", textContent: "×" });
    shut.setAttribute("aria-label", gettext("Close"));
    // The small one is here already, so it shows until the large one is.
    const picture = Object.assign(document.createElement("img"), { alt: "", referrerPolicy: "no-referrer", src: $("img", link).src });
    const large = Object.assign(new Image(), { referrerPolicy: "no-referrer", src: link.href });
    large.addEventListener("load", () => (picture.src = large.src));
    dialog.append(shut, picture);
    dialog.addEventListener("click", () => dialog.close());
    dialog.addEventListener("close", () => {
      dialog.remove();
      link.focus({ preventScroll: true });
    });
    document.body.append(dialog);
    dialog.showModal();
  });

  // A row that was changed in a list stays where it was on the screen, and the button that did it keeps the focus, so
  // that it can be pressed again. The server answers with the address of that row.
  document.addEventListener("submit", ({ target, submitter }) => {
    const row = target.closest("li[id]");
    if (!row) return;
    const kept = { hash: `#${row.id}`, top: row.getBoundingClientRect().top, button: submitter?.name };
    try {
      sessionStorage.setItem("row", JSON.stringify(kept));
    } catch {} // Nothing can be kept, so the page starts at the row.
  });
  try {
    const { hash, top, button } = JSON.parse(sessionStorage.getItem("row")) ?? {};
    sessionStorage.removeItem("row");
    const row = hash === location.hash && document.getElementById(hash.slice(1));
    if (row) {
      const pressed = button && row.querySelector(`button[name="${CSS.escape(button)}"]`);
      const back = () => {
        scrollBy({ top: row.getBoundingClientRect().top - top, behavior: "instant" });
        if (pressed) pressed.focus({ preventScroll: true });
      };
      back();
      addEventListener("load", () => requestAnimationFrame(back), { once: true }); // the browser goes to the row once more
    }
  } catch {} // Then the page starts at the row.

  // Password managers only belong where someone signs in or changes how they do (`fills` in base.html). 1Password
  // reads that from the body. LastPass, Bitwarden and Dashlane want it on each field, also on one that comes later.
  const quiet = () => {
    for (const field of document.querySelectorAll(":is(body[data-1p-ignore] :is(input, textarea, select), input[data-1p-ignore]):not([data-bwignore])")) {
      field.dataset.lpignore = "true";
      field.dataset.bwignore = "true";
      field.dataset.formType = "other";
    }
  };
  quiet();
  new MutationObserver(quiet).observe(document.body, { childList: true, subtree: true });

  // The ways to narrow a search are folded away only where there is no room beside the results.
  const sieve = $("[data-sieve]");
  if (sieve && matchMedia("(min-width: 47.5625em)").matches) sieve.open = true;

  // What fields and buttons need, on the page and again in each popup (popup.js).
  const wire = (root) => {
    // Filters apply as soon as they are changed. Not with the keyboard, where every press of an arrow is a
    // change: then the form's button appears.
    for (const form of root.querySelectorAll("[data-autosubmit]")) {
      const button = $("[data-go]", form);
      if (button) button.hidden = true;
      let typed = false;
      let changed = "";
      form.addEventListener("submit", () => {
        // With the keyboard, the page that comes starts at the choice that was made, and not at its top.
        if (!typed || !changed) return;
        try {
          sessionStorage.setItem("chosen", JSON.stringify({ path: location.pathname, name: changed }));
        } catch {} // Then it starts at the top.
      });
      form.addEventListener("keydown", () => (typed = true));
      form.addEventListener("pointerdown", () => (typed = false));
      form.addEventListener("change", (event) => {
        changed = event.target.name;
        if (!event.target.matches("select")) return;
        if (!typed) form.requestSubmit(button);
        else if (button?.hidden) {
          button.hidden = false;
          speak(interpolate(gettext("Nothing changes until you press %(button)s."), { button: button.textContent.trim() }, true));
        }
      });
    }

    for (const button of root.querySelectorAll("[data-copy]")) {
      button.addEventListener("click", async () => {
        const field = document.getElementById(button.dataset.copy);
        field.select();
        // The clipboard is only there on https and localhost; the text is selected either way.
        try {
          await navigator.clipboard.writeText(field.value);
          button.textContent = gettext("Copied");
        } catch {
          button.textContent = gettext("Press Ctrl+C");
        }
        speak(button.textContent);
      });
    }

    // Details that only some formats have, such as who reads an audiobook.
    const format = $("[name=data_format]", root);
    if (format) {
      const fit = () => {
        for (const field of root.querySelectorAll("[data-only]")) {
          field.hidden = !field.dataset.only.split(",").includes(format.value) && !$("input, select, textarea", field).value;
        }
      };
      format.addEventListener("change", fit);
      fit();
    }
    // Details that only some kinds have, such as the cards of one game. packages.plain on the server is the same.
    const plain = (text) => text.toLowerCase().normalize("NFKD").replace(/[^\p{L}\p{N}]/gu, "");
    for (const field of root.querySelectorAll("[data-of]")) {
      const way = $(`[name=${field.dataset.way}]`, root);
      const fit = () => {
        field.hidden = !field.dataset.of.split(",").includes(plain(way.value)) && !$("input, select, textarea", field).value;
      };
      way?.addEventListener("input", fit);
      if (way) fit();
    }
  };
  wire(document);
  try {
    const { path, name } = JSON.parse(sessionStorage.getItem("chosen")) ?? {};
    sessionStorage.removeItem("chosen");
    const field = path === location.pathname && $(`[data-autosubmit] [name="${CSS.escape(name)}"]`);
    if (field) {
      field.focus({ preventScroll: true });
      const result = $("[data-tells]") ?? $("main h2, main h1");
      if (result) setTimeout(() => speak(result.textContent), 700);
    }
  } catch {}
  document.addEventListener("filled", (event) => wire(event.target));

  // Cutting a spine, a card or art out of a photo: its four corners can be moved. The server does the same cut
  // (spines.straighten and cropping.flat). The photo of a card comes later, from the plugin Card scanning.
  for (const cut of document.querySelectorAll("[data-cut]")) {
    const photo = $(".photo", cut), img = $("img", photo), handles = [...photo.querySelectorAll(".corner")];
    const canvas = $("canvas", cut), pen = canvas.getContext("2d");
    const fields = ["one", "two", "three", "four"].map((name) => ["x", "y"].map((axis) => cut.elements[`${cut.dataset.prefix ?? ""}${name}_${axis}`]));
    const read = () => fields.map((pair) => pair.map((field) => Number(field.value)));
    const put = (i, place) => place.forEach((value, axis) => (fields[i][axis].value = Math.min(100, Math.max(0, value)).toFixed(1)));
    const kind = cut.dataset.cut, isCard = kind === "card"; // these stay the way up that they are held
    let pixels = null; // of the photo, no larger than the preview needs

    // The corners clockwise, so that they never cross, and from the end of the spine that goes on top.
    const standing = (corners) => {
      const [x, y] = [0, 1].map((axis) => corners.reduce((sum, corner) => sum + corner[axis], 0) / 4);
      const turn = (corner) => Math.atan2(corner[1] - y, corner[0] - x);
      let c = [...corners].sort((one, other) => turn(one) - turn(other));
      if (kind) {
        const sums = c.map((corner) => corner[0] + corner[1]), first = sums.indexOf(Math.min(...sums));
        return [...c.slice(first), ...c.slice(0, first)];
      }
      const long = (i, j) => Math.hypot(c[i][0] - c[j][0], c[i][1] - c[j][1]);
      if (long(0, 1) + long(2, 3) > long(1, 2) + long(3, 0)) c = [...c.slice(1), c[0]];
      const [right, down] = [0, 1].map((axis) => c[2][axis] + c[3][axis] - c[0][axis] - c[1][axis]);
      if ((Math.abs(down) >= Math.abs(right) ? down : right) < 0 !== cut.elements.over.checked) c = [...c.slice(2), ...c.slice(0, 2)];
      return c;
    };
    const show = () => {
      if (!pixels) return; // no photo was chosen yet
      const corners = read();
      handles.forEach((handle, i) => Object.assign(handle.style, { left: `${corners[i][0]}%`, top: `${corners[i][1]}%` }));
      const c = standing(corners.map(([x, y]) => [(x * pixels.width) / 100, (y * pixels.height) / 100]));
      const outline = c.map(([x, y]) => `${(100 * x) / pixels.width},${(100 * y) / pixels.height}`).join(" ");
      for (const line of photo.querySelectorAll("polygon")) line.setAttribute("points", outline);
      pen.clearRect(0, 0, canvas.width, canvas.height);
      const [[x0, y0], [x1, y1], [x2, y2], [x3, y3]] = c;
      const ratio = (Math.hypot(x1 - x0, y1 - y0) + Math.hypot(x2 - x3, y2 - y3)) / (Math.hypot(x2 - x1, y2 - y1) + Math.hypot(x3 - x0, y3 - y0));
      const [dx1, dx2, dx3] = [x1 - x2, x3 - x2, x0 - x1 + x2 - x3], [dy1, dy2, dy3] = [y1 - y2, y3 - y2, y0 - y1 + y2 - y3];
      const under = dx1 * dy2 - dx2 * dy1;
      if (!under || !ratio) return;
      const g = (dx3 * dy2 - dx2 * dy3) / under, h = (dx1 * dy3 - dx3 * dy1) / under;
      // As in looks.py: at least 22 wide, at most 92.
      let tall = Math.round(Math.min(canvas.height, 92 / ratio)), across = Math.round(Math.max(22, tall * ratio));
      if (isCard) {
        const [short, long] = [canvas.width, canvas.height];
        [across, tall] = ratio > 1 ? [short, Math.round(short * (short / long))] : [short, long];
      }
      if (kind === "art") {
        const size = Math.min(canvas.width / ratio, canvas.height);
        [across, tall] = [Math.max(1, Math.round(size * ratio)), Math.max(1, Math.round(size))];
      }
      const made = pen.createImageData(across, tall), fine = 3;
      for (let i = 0; i < across * tall; i++) {
        const sum = [0, 0, 0];
        for (let j = 0; j < fine * fine; j++) {
          const u = ((i % across) + ((j % fine) + 0.5) / fine) / across, v = (Math.floor(i / across) + (Math.floor(j / fine) + 0.5) / fine) / tall;
          const w = g * u + h * v + 1;
          const x = Math.floor(((x1 - x0 + g * x1) * u + (x3 - x0 + h * x3) * v + x0) / w), y = Math.floor(((y1 - y0 + g * y1) * u + (y3 - y0 + h * y3) * v + y0) / w);
          const at = 4 * (Math.min(pixels.height - 1, Math.max(0, y)) * pixels.width + Math.min(pixels.width - 1, Math.max(0, x)));
          for (let k = 0; k < 3; k++) sum[k] += pixels.data[at + k];
        }
        for (let k = 0; k < 3; k++) made.data[4 * i + k] = sum[k] / (fine * fine);
        made.data[4 * i + 3] = 255;
      }
      pen.putImageData(made, Math.round((canvas.width - across) / 2), canvas.height - tall);
    };

    // A finger covers what it is on. So it can be anywhere: the nearest corner moves along with it.
    let held = null;
    const at = (event) => {
      const box = photo.getBoundingClientRect();
      return [(100 * (event.clientX - box.left)) / box.width, (100 * (event.clientY - box.top)) / box.height];
    };
    photo.addEventListener("pointerdown", (event) => {
      if (!pixels || !event.isPrimary || event.button) return;
      const from = at(event), box = photo.getBoundingClientRect(), corners = read();
      const far = ([x, y]) => Math.hypot((x - from[0]) * box.width, (y - from[1]) * box.height);
      const which = corners.reduce((best, corner, i) => (far(corner) < far(corners[best]) ? i : best), 0);
      held = { which, from, corner: corners[which] };
      handles[which].classList.add("held");
      photo.setPointerCapture(event.pointerId);
    });
    photo.addEventListener("pointermove", (event) => {
      if (!held || !event.isPrimary) return;
      const to = at(event);
      put(held.which, held.corner.map((value, axis) => value + to[axis] - held.from[axis]));
      show();
    });
    for (const end of ["pointerup", "pointercancel"]) {
      photo.addEventListener(end, () => {
        if (held) handles[held.which].classList.remove("held");
        held = null;
      });
    }
    const KEYS = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
    photo.addEventListener("keydown", (event) => {
      const which = handles.indexOf(event.target), way = KEYS[event.key];
      if (which < 0 || !way || event.ctrlKey || event.metaKey || event.altKey) return;
      event.preventDefault();
      put(which, read()[which].map((value, axis) => value + way[axis] * (event.shiftKey ? 5 : 0.5)));
      show();
      const [across, down] = read()[which];
      speak(interpolate(gettext("%(across)s percent across, %(down)s percent down"), { across, down }, true));
    });
    cut.addEventListener("input", show);

    const other = $("[data-guesses]", cut);
    if (other) {
      const guesses = JSON.parse(other.dataset.guesses);
      let next = Number(new URL(other.href).searchParams.get("guess"));
      other.addEventListener("click", (event) => {
        if (!pixels || event.ctrlKey || event.metaKey || event.shiftKey) return;
        event.preventDefault();
        guesses[next].forEach((corner, i) => put(i, corner));
        next = (next + 1) % guesses.length;
        show();
      });
    }
    const start = () => {
      const small = document.createElement("canvas"), scale = Math.min(1, 1000 / Math.max(img.naturalWidth, img.naturalHeight));
      [small.width, small.height] = [img.naturalWidth, img.naturalHeight].map((length) => Math.round(length * scale));
      const drawn = small.getContext("2d", { willReadFrequently: true });
      drawn.drawImage(img, 0, 0, small.width, small.height);
      pixels = drawn.getImageData(0, 0, small.width, small.height);
      cut.dataset.ready = "";
      for (const hidden of [...handles, $("[data-drag]", cut), $("[data-stand]", cut)]) hidden.hidden = false;
      show();
    };
    if (img.complete && img.naturalWidth) start();
    img.addEventListener("load", start);
  }

  for (const button of document.querySelectorAll("[data-print]")) {
    button.hidden = false;
    button.addEventListener("click", () => print());
  }

  // Says that the next page is on its way, when it isn't there at once. data-stays marks what only downloads.
  const LATER = 200, LONGEST = 30000;
  let waiting = 0;
  const wait = (going) => {
    clearTimeout(waiting);
    document.documentElement.classList.toggle("waiting", going === "yes");
    if (going) waiting = setTimeout(wait, going === "yes" ? LONGEST : LATER, going === "yes" ? "" : "yes");
  };
  // On the window, so after everything that may keep the page.
  addEventListener("click", (event) => {
    const link = event.target.closest?.("a[href]");
    if (!link || event.defaultPrevented || event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    if (link.target || link.matches("[data-stays]") || link.origin !== location.origin) return;
    if (link.hash && link.pathname === location.pathname && link.search === location.search) return;
    wait("soon");
  });
  addEventListener("submit", (event) => {
    if (!event.defaultPrevented && !event.target.matches("[data-stays]")) wait("soon");
  });
  addEventListener("pagehide", () => wait(""));

  // A page that waits for something the server is doing. It looks by itself how far that is, and only what changed is
  // put in. Loaded again and again, a screen reader would start over each time. When it is done, the page is loaded once.
  const fresh = $("[data-fresh]");
  if (fresh) {
    const EVERY = fresh.dataset.fresh * 1000, SAY_EVERY = 20000;
    let said = Date.now();
    speak(fresh.textContent);
    const look = async () => {
      try {
        const answer = await fetch(location.pathname + location.search, { redirect: "manual", cache: "no-store" });
        if (![502, 503, 504].includes(answer.status)) {
          const now = answer.ok && $("[data-fresh]", new DOMParser().parseFromString(await answer.text(), "text/html"));
          if (!now) return location.replace(location.pathname + location.search);
          if (now.innerHTML !== fresh.innerHTML) {
            fresh.innerHTML = now.innerHTML;
            if (Date.now() - said > SAY_EVERY) {
              said = Date.now();
              speak(fresh.textContent);
            }
          }
        }
      } catch {
        // It is starting again, or the connection is away. The next one may get through.
      }
      setTimeout(look, EVERY);
    };
    setTimeout(look, EVERY);
  }

  // A part of the page that takes the server a while. Until it is there, and when it can't be had, its link stays.
  for (const part of document.querySelectorAll("[data-part]")) {
    const status = $("[role=status]", part), link = status.innerHTML;
    status.textContent = gettext("Looking…");
    fetch(part.dataset.part, { headers: { "X-Part": "1" } })
      .then(async (answer) => {
        if (!answer.ok || answer.redirected) throw new Error(answer.status);
        part.innerHTML = await answer.text();
        speak([...part.querySelectorAll(":scope > p, h2, h3")].map(sentence).join(" "));
      })
      .catch(() => (status.innerHTML = link));
  }

  // The cover and last details of a thing that was just added. After a minute, a reload shows how it went.
  const waits = $("[data-waits]");
  if (waits) {
    const look = async (left) => {
      try {
        const answer = await fetch(waits.dataset.waits);
        if (answer.redirected) return;
        if (answer.status === 200) {
          waits.innerHTML = await answer.text();
          const cover = $("template", waits).content.firstElementChild;
          $(".stage > .cover, .stage > a:has(> .cover)").replaceWith(cover);
          return;
        }
      } catch {
        // The next one may get through.
      }
      if (left) setTimeout(look, 1500, left - 1);
    };
    setTimeout(look, 1000, 40);
  }

  // The first price of a thing that was just added.
  const coming = $("[data-coming]");
  if (coming) {
    const look = async (left) => {
      try {
        const answer = await fetch(coming.dataset.coming);
        if (answer.redirected) return;
        if (answer.status === 200) {
          coming.innerHTML = await answer.text();
          return;
        }
      } catch {
        // The next one may get through.
      }
      if (left) setTimeout(look, 1500, left - 1);
    };
    setTimeout(look, 700, 45);
  }

  // A form that takes a while can't be sent twice.
  document.addEventListener("submit", (event) => {
    if (event.defaultPrevented || !event.target.matches("[data-once]")) return;
    setTimeout(() => {
      for (const button of event.target.querySelectorAll("button")) button.disabled = true;
    });
  });
  addEventListener("pageshow", () => {
    for (const button of document.querySelectorAll("[data-once] button")) button.disabled = false;
  });

  // Whoever comes back from saying yes somewhere else doesn't have to say here that they did.
  const linking = $("[data-looks]");
  if (linking) {
    const since = Date.now();
    document.addEventListener("visibilitychange", () => {
      if (document.hidden || Date.now() - since < linking.dataset.looks * 1000) return;
      const looked = document.createElement("input");
      Object.assign(looked, { type: "hidden", name: "looked", value: "1" });
      linking.append(looked);
      linking.requestSubmit();
    });
  }

  // Ticking many things: all or none, a row of them with Shift, and how many there are.
  for (const form of document.querySelectorAll("[data-tick]")) {
    const things = $("[data-things]", form); // where the form has other boxes too
    const boxes = [...form.elements].filter((box) => box.type === "checkbox" && (!things || things.contains(box)));
    const area = $("[data-ticks]", form);
    const status = $("[role=status]", form);
    const count = () => {
      const total = boxes.filter((box) => box.checked).length;
      status.textContent = interpolate(ngettext("%(total)s ticked", "%(total)s ticked", total), { total }, true);
    };
    const every = (checked) => () => {
      for (const box of boxes) box.checked = checked;
      count();
    };
    $("[data-every]", area).addEventListener("click", every(true));
    $("[data-none]", area).addEventListener("click", every(false));
    for (const button of form.querySelectorAll("button[name=tick]")) {
      button.addEventListener("click", (event) => {
        event.preventDefault();
        for (const box of boxes) if (box.dataset.list === button.value) box.checked = true;
        count();
      });
    }
    let last = null;
    for (const [place, box] of boxes.entries()) {
      box.addEventListener("click", (event) => {
        if (event.shiftKey && last !== null) {
          for (const between of boxes.slice(Math.min(last, place), Math.max(last, place))) between.checked = box.checked;
        }
        last = place;
        count();
      });
    }
    area.hidden = false;
    count();
    addEventListener("pageshow", count); // the browser ticks them again after going back
  }

  // Arranging a list: the buttons move a row without loading the page again, and it can be dragged. It is always
  // the other row that moves in the document, so that the one in use keeps the focus and the finger.
  const arranging = $("[data-arrange]");
  if (arranging) {
    const swap = (row, up) => {
      const other = up ? row.previousElementSibling : row.nextElementSibling;
      if (other) row[up ? "after" : "before"](other);
    };
    const tell = (row) => {
      const rows = [...row.parentElement.children];
      const values = { name: row.dataset.name, place: rows.indexOf(row) + 1, total: rows.length };
      $("[data-said]", arranging).textContent = interpolate(gettext("%(name)s is now %(place)s of %(total)s."), values, true);
    };
    arranging.addEventListener("click", (event) => {
      const button = event.target.closest("[name=move]");
      if (!button) return;
      event.preventDefault();
      const row = button.closest("li");
      swap(row, button.value.startsWith("up:"));
      tell(row);
    });
    for (const grip of arranging.querySelectorAll("[data-grip]")) {
      const row = grip.closest("li");
      grip.hidden = false;
      grip.addEventListener("pointerdown", (event) => {
        if (event.button) return;
        event.preventDefault();
        grip.setPointerCapture(event.pointerId);
        row.classList.add("held");
      });
      grip.addEventListener("pointermove", ({ clientY }) => {
        if (!row.classList.contains("held")) return;
        const middle = (other) => other.getBoundingClientRect().top + other.offsetHeight / 2;
        while (row.previousElementSibling && clientY < middle(row.previousElementSibling)) swap(row, true);
        while (row.nextElementSibling && clientY > middle(row.nextElementSibling)) swap(row, false);
        if (clientY < 50) scrollBy(0, -14);
        if (clientY > innerHeight - 50) scrollBy(0, 14);
      });
      grip.addEventListener("lostpointercapture", () => {
        row.classList.remove("held");
        tell(row);
      });
    }
  }

  // On a new server, the time zone and clock of whoever sets it up are the best guess.
  const guess = $("[data-guess]");
  if (guess) {
    const mine = Intl.DateTimeFormat(undefined, { hour: "numeric" }).resolvedOptions();
    const found = { language: navigator.language.split("-")[0], time_zone: mine.timeZone, hours: mine.hour12 ? "12" : "24" };
    for (const key of guess.dataset.guess.split(" ")) {
      const list = guess.elements[key];
      if ([...list.options].some((option) => option.value === found[key])) list.value = found[key];
    }
  }

  // Passkeys: fetch what the browser needs, let it ask the person, and send its answer as a normal form.
  const bytes = (text) => Uint8Array.from(atob(text.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));
  const text = (buffer) =>
    btoa(String.fromCharCode(...new Uint8Array(buffer))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  for (const form of window.PublicKeyCredential ? document.querySelectorAll("[data-passkey]") : []) {
    form.hidden = false;
    for (const note of document.querySelectorAll("[data-no-passkeys]")) note.hidden = true;
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const button = $("button", form);
      const problem = $("[role=alert]", form);
      button.disabled = true;
      problem.textContent = "";
      try {
        const reply = await fetch(form.dataset.options, { method: "POST", body: new FormData(form) });
        // Sent somewhere else means the person has to confirm who they are first.
        if (reply.redirected) return location.assign(reply.url);
        if (!reply.ok) throw new Error(reply.status);
        const publicKey = await reply.json();
        publicKey.challenge = bytes(publicKey.challenge);
        if (publicKey.user) publicKey.user.id = bytes(publicKey.user.id);
        for (const list of [publicKey.excludeCredentials, publicKey.allowCredentials]) {
          for (const key of list ?? []) key.id = bytes(key.id);
        }
        const made = await navigator.credentials[form.dataset.passkey]({ publicKey });
        const response = {};
        for (const part of ["clientDataJSON", "attestationObject", "authenticatorData", "signature", "userHandle"]) {
          if (made.response[part]) response[part] = text(made.response[part]);
        }
        form.elements.answer.value = JSON.stringify({ id: made.id, rawId: text(made.rawId), type: made.type, response });
        form.submit();
      } catch (error) {
        button.disabled = false;
        button.focus();
        problem.textContent =
          { NotAllowedError: gettext("No passkey was used. Try again when you're ready."), InvalidStateError: gettext("This device already has a passkey for your account.") }[error.name] ??
          gettext("The passkey didn't work. Check your connection and try again.");
      }
    });
  }

  const rows = $("#field-rows");
  if (rows) {
    const watch = (row) => {
      const kind = $("select", row);
      const show = () => (row.dataset.kind = kind.value);
      kind.addEventListener("change", show);
      show();
      // Rows have the same fields, so each is a group with the name of its own.
      const label = $("[name=field_label]", row);
      const unnamed = row.getAttribute("aria-label");
      label.addEventListener("input", () => row.setAttribute("aria-label", label.value.trim() || unnamed));
      $("[data-remove]", row).addEventListener("click", () => {
        const next = row.nextElementSibling ?? row.previousElementSibling;
        row.remove();
        (next ? $("[data-remove]", next) : $("#add-field")).focus();
        speak(interpolate(gettext("%(name)s is removed."), { name: row.getAttribute("aria-label") }, true));
      });
    };
    for (const row of rows.children) watch(row);
    $("#add-field").addEventListener("click", () => {
      const row = $("#field-row").content.firstElementChild.cloneNode(true);
      rows.append(row);
      watch(row);
      $("input:not([type=hidden])", row).focus();
    });
  }

  // Finding things: results load under the box, so a barcode scanner can keep going.
  const finder = $("#finder:not([data-plain])"); // a plain one loads a page, as any form does
  if (finder) {
    const input = $("input[name=q]", finder);
    const results = $("#results");
    const auto = $("#auto-add");
    const recent = $("#recent");
    // Set by scan.js for a barcode the camera read.
    const scanned = () => "scanned" in finder.dataset;
    let turn = 0;

    auto.checked = localStorage.getItem("auto-add") === "yes";
    auto.addEventListener("change", () => localStorage.setItem("auto-add", auto.checked ? "yes" : "no"));

    const ask = async (url) => {
      const answer = await fetch(url, { headers: { "X-Fragment": "1" }, cache: "no-store" });
      if (!answer.ok || answer.redirected) throw new Error(answer.status);
      return answer.text();
    };
    const say = (text) => {
      const line = document.createElement("p");
      line.textContent = text;
      results.replaceChildren(line);
      speak(text);
    };
    // How many there are and what the first is, instead of reading out everything that came.
    const tellFound = () => {
      const found = results.querySelectorAll(".found > li");
      if (!found.length) return speak([...results.querySelectorAll("h2, .errorlist")].map(sentence).join(" "));
      const words = ngettext("%(total)s found: %(first)s.", "%(total)s found. The first is %(first)s.", found.length);
      const first = [...found[0].querySelectorAll("h3, .owned")].map(sentence).join(" ").replace(/\.$/, "");
      speak(interpolate(words, { total: found.length, first }, true));
    };

    // Something was added, here or in a popup. The results stay, for the next one out of them.
    document.addEventListener("kept", ({ detail: { spine, title, count } }) => {
      if (count && $("#into-count")) $("#into-count").textContent = count;
      if (spine) {
        recent.prepend(spine);
        $("#recent-area").hidden = false;
      }
      if (document.querySelector("dialog[open]")) return;
      finder.dispatchEvent(new CustomEvent("added", { detail: title }));
      // After a barcode, a scanner can go on. On a phone the keyboard would cover what was added.
      if (!scanned() && $("[data-barcode]", results)) {
        input.focus({ preventScroll: true });
        input.select();
      }
    });
    // One more or one fewer of a card, coin or stamp, before it is added.
    document.addEventListener("click", (event) => {
      const step = event.target.closest?.("[data-step]");
      if (!step) return;
      const many = $("input", step.parentElement);
      many.value = Math.min(Number(many.max), Math.max(1, (parseInt(many.value, 10) || 1) + Number(step.dataset.step)));
      speak(many.value);
    });
    results.addEventListener("notkept", () => finder.dispatchEvent(new Event("choose")));

    finder.addEventListener("submit", async (event) => {
      event.preventDefault();
      const picture = finder.elements.picture?.value; // of a card, from scan.js
      const name = picture ? "picture" : "q";
      const query = picture || input.value.trim();
      const closer = picture && finder.elements.closer?.value; // and what a closer look at it found
      if (!query) return;
      const mine = ++turn;
      say(gettext("Looking…"));
      try {
        const address = `${finder.action}?${name}=${encodeURIComponent(query)}${closer ? `&closer=${encodeURIComponent(closer)}` : ""}`;
        const markup = await ask(address);
        if (mine !== turn) return;
        results.innerHTML = markup;
        // So that the back button returns to these results.
        history.replaceState(null, "", address);
        // And so that choosing whose they are, or where they go, does too.
        for (const asked of finder.parentElement.querySelectorAll("form[data-autosubmit] input[type=hidden]")) {
          if (asked.name === "q" || asked.name === "picture") Object.assign(asked, { name, value: query });
          else if (asked.name !== "box") asked.remove();
        }
        if (closer) {
          for (const form of finder.parentElement.querySelectorAll("form[data-autosubmit]")) {
            form.append(Object.assign(document.createElement("input"), { type: "hidden", name: "closer", value: closer }));
          }
        }
        if (!scanned()) input.select();
        const certain = $("[data-certain] form[data-quick]", results);
        if (auto.checked && certain) return certain.requestSubmit();
        tellFound();
      } catch {
        if (mine === turn) say(gettext("The search didn't work. Check your connection and try again."));
      }
      if (mine === turn) finder.dispatchEvent(new Event("choose"));
    });
  }
}
