// Stands in for the server in the demo: searching and filtering work, and the rest says why it doesn't.
{
  const $ = (selector) => document.querySelector(selector);

  const note = document.createElement("p");
  note.className = "demo-note";
  note.setAttribute("role", "status");
  let timer;
  const say = (text) => {
    note.textContent = text;
    document.body.append(note);
    clearTimeout(timer);
    timer = setTimeout(() => note.remove(), 5000);
  };

  const words = (text) => text.toLowerCase().split(/\s+/).filter(Boolean);
  const asked = new URLSearchParams(location.search);

  // A collection: build_site.py wrote down what each choice shows, in its order.
  const data = $("#demo-filters") && JSON.parse($("#demo-filters").textContent);
  const form = data && $('form[data-autosubmit][role="search"]');
  // Where a collection starts with its sections, a choice leads on to all of its things.
  if (form && $(".sections")) {
    form.addEventListener("submit", () => {
      const chosen = new URLSearchParams([...new FormData(form)].filter(([, value]) => value));
      location.href = `part-_all/?${chosen}`;
    });
  } else if (form) {
    const list = $(".floor .shelf, .album, .grid, tbody");
    const things = new Map([...list.children].map((element) => {
      const link = element.matches("a") ? element : element.querySelector("a");
      return [Number(link.getAttribute("href").match(/(\d+)\/$/)[1]), element];
    }));
    const nothing = document.createElement("div");
    nothing.className = "wrap";
    nothing.innerHTML = "<h2>Nothing matches</h2>";

    const show = () => {
      const chosen = new URLSearchParams();
      let ids = data.choices.sort[form.elements.sort.value];
      for (const [name, choices] of Object.entries(data.choices)) {
        const value = form.elements[name].value;
        if (value) chosen.set(name, value);
        if (name !== "sort") ids = ids.filter((id) => choices[value].includes(id));
      }
      const query = form.elements.q.value.trim();
      if (query) chosen.set("q", query);
      ids = ids.filter((id) => words(query).every((word) => data.text[id].includes(word)));
      list.replaceChildren(...ids.map((id) => things.get(id)));
      if (ids.length) nothing.remove();
      else list.before(nothing);
      // Kept in the address, so it is still there in another view and after going back.
      history.replaceState(null, "", `?${chosen}`);
      for (const link of document.querySelectorAll(".pick a")) link.search = chosen;
    };
    for (const [name, value] of asked) {
      const choice = form.elements.namedItem(name); // only ever a field, whatever the address says
      if (choice) choice.value = value;
    }
    if (asked.size) show();
    form.addEventListener("submit", show);
    // The headings of the table sort it, like the choice in the form.
    const headings = [...document.querySelectorAll("th [data-sort]")];
    const mark = () => {
      for (const { dataset, parentElement } of headings) {
        if (dataset.sort === form.elements.sort.value) parentElement.setAttribute("aria-sort", "ascending");
        else parentElement.removeAttribute("aria-sort");
      }
    };
    mark();
    form.addEventListener("submit", mark);
    for (const heading of headings) {
      heading.removeAttribute("data-off");
      heading.addEventListener("click", (event) => {
        event.preventDefault();
        form.elements.sort.value = heading.dataset.sort;
        show();
        mark();
      });
    }
  }

  // The search page: the same rules as inventory/facets.py, over the things build_site.py wrote down.
  const sieve = $("[data-sieve]");
  if (sieve) {
    const query = asked.get("q") ?? "";
    $("form.find input").value = query;
    const facets = [...sieve.querySelectorAll("[data-facet]")];
    const facetKeys = new Set(facets.map(({ dataset }) => dataset.facet));
    for (const name of asked.keys()) if (!/^(q|sort|page|(from|to)\..*)$/.test(name)) facetKeys.add(name);
    const picked = new Map([...facetKeys].map((key) => [key, asked.getAll(key).filter(Boolean)]));
    const link = (without, more = []) => {
      const left = [...asked].filter(([name, value]) => value && !without.some(([n, v]) => n === name && v === value));
      return `?${new URLSearchParams([...left, ...more])}`;
    };
    for (const input of sieve.querySelectorAll("form [name]")) if (asked.has(input.name)) input.value = asked.get(input.name);
    const between = ({ at }) => [...asked].every(([name, value]) => {
      const [end, key] = [name.slice(0, name.indexOf(".")), name.slice(name.indexOf(".") + 1)];
      if (!value || !["from", "to"].includes(end)) return true;
      if (!(key in at)) return false;
      const [mine, bound] = key === "got" ? [at[key], value] : [Number(at[key]), Number(value)];
      return end === "from" ? mine >= bound : mine <= bound;
    });
    fetch("things.json").then((answer) => answer.json()).then((all) => {
      const fits = all.filter((thing) => words(query).every((word) => thing.text.includes(word)) && between(thing));
      const has = (thing, key) => !picked.get(key).length || picked.get(key).some((value) => value in (thing.in[key] ?? {}));
      const keys = [...picked.keys()];
      const sort = asked.get("sort") in all[0].order ? asked.get("sort") : "title";
      const found = fits.filter((thing) => keys.every((key) => has(thing, key)));
      found.sort((a, b) => a.order[sort] - b.order[sort]);
      $("h1").textContent = !found.length ? (query ? `No “${query}” yet` : "Nothing here")
        : query ? `${found.length} for “${query}”` : `${found.length} thing${found.length === 1 ? "" : "s"}`;
      $(".grid").innerHTML = found.map(({ card }) => `<li>${card}</li>`).join("");
      $(".pages")?.remove();
      const pick = $("[data-pick]");
      if (pick) {
        pick.removeAttribute("data-off");
        pick.hidden = !found.length;
        pick.addEventListener("click", (event) => {
          event.preventDefault();
          const things = $(".grid").children;
          location.href = things[Math.floor(Math.random() * things.length)].querySelector("a").href;
        });
      }

      const chips = query ? [[`“${query}”`, link([["q", query]])]] : [];
      const about = asked.get("matching");
      if (about) chips.push([`Matches ${about}`, link([["matching", about]])]);
      for (const facet of facets) {
        const key = facet.dataset.facet;
        const pool = fits.filter((thing) => keys.every((other) => other === key || has(thing, other)));
        for (const choice of facet.querySelectorAll("a")) {
          const value = choice.dataset.key;
          const total = pool.filter((thing) => value in (thing.in[key] ?? {})).length;
          const on = picked.get(key).includes(value);
          choice.parentElement.hidden = !total && !on;
          choice.querySelector("small").textContent = total;
          choice.href = on ? link([[key, value]]) : link([], [[key, value]]);
          if (on) {
            choice.setAttribute("aria-current", "true");
            chips.push([`${facet.querySelector("h2").textContent}: ${choice.firstElementChild.textContent}`, choice.href]);
          }
        }
        for (const more of facet.querySelectorAll("details")) more.hidden = !more.querySelector("li:not([hidden])");
        facet.hidden = !facet.querySelector("li:not([hidden])");
      }
      for (const [name, value] of asked) {
        const input = value && /^(from|to)\./.test(name) && sieve.querySelector(`[name="${CSS.escape(name)}"]`);
        if (input) chips.push([`${input.getAttribute("aria-label")} ${value}`, link([[name, value]])]);
      }
      const list = document.createElement("ul");
      list.className = "narrowed";
      for (const [text, href] of chips) {
        const chip = document.createElement("a");
        chip.href = href;
        chip.textContent = `${text} ×`;
        list.append(document.createElement("li"));
        list.lastChild.append(chip);
      }
      if (chips.length) $(".sift").before(list);
    }).catch(() => say("The search didn't load. Reload to try again."));
  }

  const noLookups =
    "Lookups ask Open Library, MusicBrainz and others through your own server, so they don't work in this demo.";

  // Before app.js sees them.
  document.addEventListener("submit", (event) => {
    if (event.target.matches("form.find, [data-sieve] form")) return;
    event.preventDefault();
    if (event.target === form) return;
    event.stopImmediatePropagation();
    say(event.target.id === "finder"
      ? noLookups
      : "Nothing is saved in this demo. This works once you run your own.");
  }, true);
  document.addEventListener("click", (event) => {
    if (!event.target.closest("#open-camera")) return;
    // Before scan.js asks for the camera.
    event.stopImmediatePropagation();
    say(noLookups);
  }, true);
  document.addEventListener("click", (event) => {
    if (!event.target.closest("a[data-off]")) return;
    event.preventDefault();
    say("This page isn't in the demo.");
  });
}
