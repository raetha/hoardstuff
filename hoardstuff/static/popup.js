// Short tasks in a popup over the page they were started from. What opens one is a normal link or form with
// data-popup, and the page it leads to is a normal page, so all of it works without this too.
//
//   data-popup         afterwards the page behind is loaded again, at the same spot, to show what changed
//   data-popup="keep"  the page behind stays exactly as it is, and the button says "Added"
//   data-popup="go"    afterwards it goes where the task leads, such as to the collection of what was removed
//
// A form with data-quick has nothing to fill in: it is sent without leaving the page, like "keep".
// In a popup, data-cancel closes it and data-onward opens the next step in it.
if (window.HTMLDialogElement) {
  const $ = (selector, root = document) => root.querySelector(selector);
  const SAID_FOR = 8000;
  const NAMES = ["id", "for", "list", "form", "aria-describedby", "aria-labelledby", "data-copy"];

  const states = new WeakMap();
  const popupOf = (element) => element.closest("dialog.popup");
  const topmost = () => [...document.querySelectorAll("dialog.popup[open]")].at(-1);
  const address = (path, base = location.href) => new URL(path, base);

  // ---- what there is to say, over the page so that nothing on it moves

  const voice = () => {
    const place = document.createElement("div");
    place.className = "said";
    place.setAttribute("role", "status");
    // It can lie over a button, so a tap takes it away.
    place.addEventListener("click", (event) => event.target.closest("a, form") || place.replaceChildren());
    return place;
  };
  document.body.append(voice());

  const say = (body) => {
    const place = $(":scope > .said", topmost() ?? document.body);
    const shown = [...body.children].filter((one) => !one.matches("template"));
    for (const one of shown) one.removeAttribute("role");
    place.replaceChildren(...shown);
    clearTimeout(place.timer);
    // What went wrong stays until something else is said, and so does what can be undone.
    if (!$(".error, form", place)) place.timer = setTimeout(() => place.replaceChildren(), SAID_FOR);
  };
  const words = (text, kind = "") => {
    const body = document.createElement("div");
    body.innerHTML = '<ul class="notes"><li></li></ul>';
    $("li", body).className = kind;
    $("li", body).textContent = text;
    return body;
  };

  // Loads a page, with what to say there and what to focus again. Without storage it only loads.
  const leave = (to, body, opener) => {
    const same = to.pathname === location.pathname && to.search === location.search;
    try {
      const back = same ? opener?.getAttribute("href") : null;
      sessionStorage.setItem("popup", JSON.stringify({ said: body?.innerHTML ?? "", back }));
    } catch {}
    if (same) location.reload();
    else location.assign(to);
  };
  try {
    const { said, back } = JSON.parse(sessionStorage.getItem("popup")) ?? {};
    sessionStorage.removeItem("popup");
    if (back) $(`a[data-popup][href="${CSS.escape(back)}"]`)?.focus({ preventScroll: true });
    if (said) {
      const body = document.createElement("div");
      body.innerHTML = said;
      setTimeout(say, 100, body); // a screen reader only notices what changes after the page is there
    }
  } catch {}

  // ---- asking the server

  const ask = async (to, options = {}) => {
    const answer = await fetch(to, { ...options, headers: { "X-Popup": "1" }, cache: "no-store" });
    const page = new DOMParser().parseFromString(await answer.text(), "text/html");
    // Signed out meanwhile. The page behind leads to signing in, and back to itself.
    if ($("main.door", page)) {
      location.reload();
      return new Promise(() => {});
    }
    const done = answer.headers.get("X-Popup-Done");
    const main = $("main", page);
    if (!done && !main) throw new Error(answer.status);
    return { url: address(answer.url), ok: answer.ok, clash: answer.status === 409, done: done && address(done), body: page.body, main };
  };

  // Where a form goes. One without an address goes to the page it is on, which in a popup is the popup's.
  const target = (form, button) => {
    const base = states.get(popupOf(form))?.url ?? location.href;
    const to = address(button?.getAttribute("formaction") ?? form.getAttribute("action") ?? base, base);
    const given = new FormData(form, button);
    if (form.method === "post") return [to, { method: "POST", body: given }];
    to.search = new URLSearchParams(given);
    return [to];
  };

  // ---- the popup

  const lock = (on) => {
    const { style, clientWidth } = document.documentElement;
    // The room of the scroll bar is kept, so that the page doesn't shift.
    if (on && innerWidth > clientWidth) style.scrollbarGutter = "stable";
    if (!on) style.scrollbarGutter = "";
    style.overflow = on ? "hidden" : "";
  };

  const make = (opener) => {
    const dialog = document.createElement("dialog");
    dialog.className = "popup";
    const shut = document.createElement("button");
    shut.type = "button";
    shut.className = "shut";
    shut.textContent = "×";
    shut.setAttribute("aria-label", gettext("Close"));
    const inside = document.createElement("div");
    inside.className = "inside";
    dialog.append(shut, inside, voice());
    const state = { opener, mode: opener.closest("[data-popup]").dataset.popup, turn: 0, typed: false, warned: false, changed: false };
    states.set(dialog, state);

    // Once, for what someone typed: a slip shouldn't lose it.
    const held = () => {
      if (!state.typed || state.warned) return false;
      state.warned = true;
      say(words(gettext("What you filled in isn't saved. Do that again to close this anyway.")));
      return true;
    };
    shut.addEventListener("click", () => dialog.close());
    dialog.addEventListener("input", () => {
      state.typed = true;
      state.warned = false;
    });
    dialog.addEventListener("cancel", (event) => {
      // Choosing no file also says cancel.
      if (event.target === dialog && held()) event.preventDefault();
    });
    dialog.addEventListener("pointerdown", (event) => {
      const { left, right, top, bottom } = dialog.getBoundingClientRect();
      const { clientX: x, clientY: y } = event;
      if (event.target !== dialog || (x >= left && x <= right && y >= top && y <= bottom)) return;
      event.preventDefault();
      if (!held()) dialog.close();
    });
    dialog.addEventListener("close", () => {
      state.turn++;
      dialog.remove();
      if (!topmost()) lock(false);
      if (!state.changed) return;
      const around = popupOf(opener);
      if (state.mode === "keep") {
        if (around) states.get(around).changed = true;
      } else leave(address(location.href), null, opener);
    });

    document.body.append(dialog);
    lock(true);
    dialog.showModal();
    return dialog;
  };

  const fill = (dialog, { url, main }) => {
    const state = states.get(dialog);
    const inside = $(".inside", dialog);
    state.url = url;
    // The page behind can have fields with the same names.
    state.prefix ??= `popup-${document.querySelectorAll("dialog.popup").length}-`;
    for (const name of NAMES) {
      for (const one of main.querySelectorAll(`[${name}]`)) {
        one.setAttribute(name, one.getAttribute(name).split(" ").map((id) => state.prefix + id).join(" "));
      }
    }
    // Addresses go from the page it is, not from the one behind it.
    for (const name of ["href", "src"]) {
      for (const one of main.querySelectorAll(`[${name}]`)) one.setAttribute(name, address(one.getAttribute(name), url));
    }
    inside.replaceChildren(...main.childNodes);
    dialog.scrollTop = 0;
    const heading = $("h1, h2", inside);
    if (heading) {
      dialog.setAttribute("aria-label", heading.textContent);
      heading.tabIndex = -1;
    }
    const wrong = $("[aria-invalid=true]", inside);
    (wrong ?? heading ?? dialog).focus();
    // The field that was just replaced had the same name, so screen readers may not notice that this is another one.
    if (wrong) speak([...inside.querySelectorAll(".errorlist")].map(({ textContent }) => textContent).join(" "));
    dialog.dispatchEvent(new CustomEvent("filled", { bubbles: true }));
  };

  // Opens a page in the popup, or sends one of its forms.
  const load = async (dialog, to, options) => {
    const state = states.get(dialog);
    if (state.busy) return;
    const inside = $(".inside", dialog);
    const sending = Boolean(options);
    const turn = ++state.turn;
    state.busy = true;
    inside.setAttribute("aria-busy", "true");
    let got;
    try {
      got = await ask(to, options);
    } catch {
      if (turn !== state.turn) return;
      const problem = gettext("That didn't work. Check your connection and try again.");
      if (state.url) say(words(problem, "error"));
      else $("p", inside).textContent = problem;
    } finally {
      state.busy = false;
      inside.removeAttribute("aria-busy");
    }
    if (!got) return;
    const open = turn === state.turn; // or closed while it was sent
    if (got.done) return finish(dialog, got, open);
    if (!open) return;
    // Someone else was quicker. What was filled in stays, to send again.
    if (got.clash && state.url) return say(words($("p", got.main).textContent, "error"));
    if (!sending) state.typed = false;
    fill(dialog, got);
  };

  const open = (opener, to, options) => {
    const dialog = make(opener);
    dialog.setAttribute("aria-label", opener.textContent.trim());
    const line = document.createElement("p");
    line.className = "wrap";
    line.textContent = gettext("Loading…");
    $(".inside", dialog).append(line);
    load(dialog, to, options);
  };

  const finish = (dialog, { done, body }, open) => {
    const state = states.get(dialog);
    const { opener, mode } = state;
    if ($(".error", body)) {
      if (open && !state.url) dialog.close();
      return say(body);
    }
    if (open && done.pathname === state.url?.pathname) {
      // A step that leads back to the same page, such as adding a link to a wish.
      state.changed = true;
      state.typed = false;
      say(body);
      return load(dialog, done);
    }
    state.changed = false;
    if (open) dialog.close();
    if (mode === "keep") kept(opener, body);
    else leave(mode === "go" ? done : address(location.href), body, opener);
  };

  // ---- adding without leaving

  const kept = (opener, body) => {
    const around = popupOf(opener);
    if (around) Object.assign(states.get(around), { changed: true, typed: false });
    const spine = $("template", body)?.content.firstElementChild;
    const title = $("a", body)?.textContent;
    const count = $("[data-into-count]", body)?.textContent;
    say(body);
    const row = opener.closest(".found li");
    if (row) {
      const button = (!opener.closest("[data-quick]") && $("[data-quick] .btn", row)) || opener;
      button.style.minWidth = `${button.getBoundingClientRect().width}px`;
      button.textContent = gettext("Added");
      button.removeAttribute("aria-label");
      button.setAttribute("aria-disabled", "true");
    } else opener.closest("form")?.reset(); // other seasons can be in another set
    opener.dispatchEvent(new CustomEvent("kept", { bubbles: true, detail: { spine, title, count } }));
  };

  const quick = async (form, button) => {
    if (form.ariaBusy) return;
    form.ariaBusy = "true";
    try {
      const { ok, done, body, main } = await ask(...target(form, button));
      if (done && !$(".error", body)) return kept(button, body);
      say(done ? body : words((!ok && $("p", main)?.textContent) || gettext("That didn't work. Try again."), "error"));
    } catch {
      say(words(gettext("That couldn't be added. Check your connection and try again."), "error"));
    } finally {
      form.ariaBusy = null;
    }
    form.dispatchEvent(new CustomEvent("notkept", { bubbles: true }));
  };

  // ---- what starts it all

  document.addEventListener("click", (event) => {
    if (event.target.closest?.("[aria-disabled=true]")) return event.preventDefault();
    const link = event.target.closest?.("a[href]");
    if (!link || event.defaultPrevented || event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    const dialog = popupOf(link);
    if (link.matches("[data-popup]:not([data-off])")) {
      event.preventDefault();
      open(link, address(link.getAttribute("href"), states.get(dialog)?.url));
    } else if (dialog && link.matches("[data-cancel]")) {
      event.preventDefault();
      dialog.close();
    } else if (dialog) {
      const { url } = states.get(dialog);
      const to = address(link.getAttribute("href"), url);
      if (!link.matches("[data-onward]") && (to.origin !== url.origin || to.pathname !== url.pathname)) return;
      event.preventDefault();
      load(dialog, to);
    }
  });

  document.addEventListener("submit", (event) => {
    const { target: form, submitter: button } = event;
    if (event.defaultPrevented) return;
    const opener = [button, form].find((one) => one?.matches("[data-popup]"));
    const dialog = popupOf(form);
    if (opener) open(button ?? form, ...target(form, button));
    else if (form.matches("[data-quick]")) quick(form, button ?? $(".btn", form));
    else if (dialog) {
      const [to, options] = target(form, button);
      if (!options && to.pathname !== states.get(dialog).url.pathname) return;
      load(dialog, to, options);
    } else return;
    event.preventDefault();
  });
}
