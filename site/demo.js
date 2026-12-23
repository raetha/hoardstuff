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
  if (form) {
    const list = $(".floor .shelf, .grid, tbody");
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
    for (const [name, value] of asked) if (form.elements[name]) form.elements[name].value = value;
    if (asked.size) show();
    form.addEventListener("submit", show);
  }

  // The search page.
  if (new URL($("form.find")?.action ?? "about:blank").pathname === location.pathname && asked.get("q")) {
    const query = asked.get("q");
    $("form.find input").value = query;
    fetch("things.json").then((answer) => answer.json()).then((all) => {
      const found = all.filter(({ text }) => words(query).every((word) => text.includes(word)));
      $("h1").textContent = found.length ? `${found.length} for “${query}”` : `No “${query}” yet`;
      $(".grid").innerHTML = found.map(({ card }) => card).join("");
    }).catch(() => say("The search didn't load. Reload to try again."));
  }

  const noLookups =
    "Lookups ask Open Library, MusicBrainz and others through your own server, so they don't work in this demo.";

  // Before app.js sees them.
  document.addEventListener("submit", (event) => {
    if (event.target.matches("form.find")) return;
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
    if (!event.target.closest("[data-off]")) return;
    event.preventDefault();
    say("This page isn't in the demo.");
  });
}
