// The page that shows the offline copy. Nothing in here may need the server.
{
  const $ = (selector, root = document) => root.querySelector(selector);
  const { offlineCopy } = window;
  const state = $("#offline-state");
  const problem = $("#offline-problem");
  const finder = $("#finder");
  const input = $("input[name=q]", finder);
  const results = $("#results");
  const more = $("#offline-more");
  const AT_ONCE = 100;

  let copy; // {shelves, things}
  let found = [];
  let shown = 0;

  const show = (part) => {
    for (const one of ["cannot", "off", "on"]) $(`#offline-${one}`).hidden = one !== part;
  };
  const many = (n, word) => `${n.toLocaleString()} ${word}${n === 1 ? "" : "s"}`;
  const when = (time) => {
    const minutes = Math.round((Date.now() - time) / 60000);
    if (minutes < 2) return "a moment ago";
    if (minutes < 60) return `${minutes} minutes ago`;
    if (minutes < 24 * 60) return `${many(Math.round(minutes / 60), "hour")} ago`;
    return `on ${new Date(time).toLocaleDateString(undefined, { day: "numeric", month: "long" })}`;
  };

  const plain = (text) => text.toLowerCase().normalize("NFD").replace(/\p{M}/gu, "");

  // The same barcode written in another way, as identifiers.py has it: ISBN-13 without the price
  // beside it, and a UPC without its extra zero.
  const barcode = (text) => {
    const code = text.replace(/[\s-]/g, "").toUpperCase();
    if (/^\d{9}[\dX]$/.test(code)) {
      const start = `978${code.slice(0, 9)}`;
      const total = [...start].reduce((sum, digit, i) => sum + digit * (i % 2 ? 3 : 1), 0);
      return start + ((10 - (total % 10)) % 10);
    }
    const isbn = /^(97[89]\d{10})(\d{2}|\d{5})$/.exec(code);
    if (isbn) return isbn[1];
    return /^0\d{12}(\d{2}|\d{5})?$/.test(code) ? code.slice(1) : code;
  };

  const element = (name, text, className = "") => {
    const made = document.createElement(name);
    made.textContent = text;
    made.className = className;
    return made;
  };

  const row = (thing) => {
    const line = document.createElement("li");
    line.style.setProperty("--c", thing.color);
    line.append(element("strong", thing.title));
    const by = [thing.maker, thing.year].filter(Boolean).join(", ");
    if (by) line.append(element("span", by));
    const about = [thing.series, thing.kind, thing.copies > 1 && `${thing.copies} copies`, thing.box && `in ${thing.box}`]
      .filter(Boolean).join(", ");
    const where = `${thing.whose ? `${thing.whose}, in` : "In"} ${copy.shelves[thing.in]}`;
    line.append(element("small", about ? `${about}. ${where}` : where, "soft"));
    return line;
  };

  const showMore = () => {
    $("ul", results).append(...found.slice(shown, shown + AT_ONCE).map(row));
    shown = Math.min(shown + AT_ONCE, found.length);
    more.hidden = shown === found.length;
  };

  const search = () => {
    const query = input.value.trim();
    const code = barcode(query);
    const words = plain(query).split(/\s+/).filter(Boolean);
    found = copy.things.filter((thing) => thing.code && thing.code.toUpperCase() === code);
    if (!found.length) found = copy.things.filter((thing) => words.every((word) => thing.text.includes(word)));
    const title = found.length
      ? query ? `${many(found.length, "thing")} for “${query}”` : many(found.length, "thing")
      : query ? `No “${query}” in this copy` : "Nothing in this copy yet";
    results.replaceChildren(element("h2", title), element("ul", "", "kept"));
    shown = 0;
    showMore();
  };

  const open = async () => {
    copy = await offlineCopy.things();
    if (!copy || !offlineCopy.about()) return false;
    for (const thing of copy.things) {
      thing.text = plain([thing.title, thing.maker, thing.year, thing.series, thing.kind, thing.box, thing.code]
        .join("\n"));
    }
    show("on");
    search();
    return true;
  };

  const say = (reached) => {
    const { saved } = offlineCopy.about();
    state.textContent = `${reached ? "Saved" : "HoardStuff can't be reached, so this is the copy saved"} ${when(saved)}.`;
    $("#offline-again").hidden = reached;
  };

  const gone = (text) => {
    copy = null;
    results.replaceChildren();
    state.textContent = text;
    show("off");
  };

  const refresh = async () => {
    try {
      if (!(await offlineCopy.update())) {
        gone("You're signed out here, so the copy is deleted.");
        return location.assign("/login/");
      }
      await open();
      say(true);
    } catch {
      if (offlineCopy.tooOld()) {
        await offlineCopy.drop();
        return gone("The copy hadn't been updated for 30 days, so it is deleted.");
      }
      say(false);
    }
  };

  // One thing at a time, and it can be pressed again when it didn't work.
  const press = (button, work) =>
    $(button).addEventListener("click", async () => {
      $(button).disabled = true;
      problem.textContent = "";
      try {
        await work();
      } catch {
        problem.textContent = "That didn't work. Check your connection and try again.";
      }
      $(button).disabled = false;
    });

  press("#offline-start", async () => {
    await offlineCopy.start();
    await open();
    say(true);
  });
  press("#offline-update", refresh);
  press("#offline-stop", async () => {
    await offlineCopy.drop();
    gone("The copy is deleted from this device.");
  });
  $("#offline-again").addEventListener("click", () => location.reload());
  more.addEventListener("click", showMore);
  finder.addEventListener("submit", (event) => {
    event.preventDefault();
    if (!copy) return;
    search();
    finder.dispatchEvent(new Event("choose")); // scan.js then puts the camera away
  });

  // Browsers that can install it by themselves offer it here. The others have it in their menu.
  const install = $("#install");
  addEventListener("beforeinstallprompt", (event) => {
    event.preventDefault();
    const button = $("button", install);
    button.hidden = false;
    button.onclick = () => event.prompt();
  });
  install.hidden = matchMedia("(display-mode: standalone)").matches;

  (async () => {
    if (!offlineCopy.possible) return show("cannot");
    if (offlineCopy.tooOld() || !(await open())) {
      if (!offlineCopy.about()) return show("off");
    } else say(true);
    await refresh();
  })();
}
