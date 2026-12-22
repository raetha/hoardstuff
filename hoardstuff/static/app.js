// Small helpers for pages that also work without them.
{
  const $ = (selector, root = document) => root.querySelector(selector);

  // Menus close when you click elsewhere.
  document.addEventListener("click", (event) => {
    for (const menu of document.querySelectorAll("details.menu[open]")) {
      if (!menu.contains(event.target)) menu.open = false;
    }
  });

  // Filters apply as soon as they are changed.
  for (const select of document.querySelectorAll("[data-autosubmit] select")) {
    select.addEventListener("change", () => select.form.requestSubmit());
  }

  for (const button of document.querySelectorAll("[data-copy]")) {
    button.addEventListener("click", async () => {
      const field = document.getElementById(button.dataset.copy);
      field.select();
      // The clipboard is only there on https and localhost; the text is selected either way.
      try {
        await navigator.clipboard.writeText(field.value);
        button.textContent = "Copied";
      } catch {
        button.textContent = "Press Ctrl+C";
      }
    });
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

  const rows = $("#field-rows");
  if (rows) {
    const watch = (row) => {
      const kind = $("select", row);
      const show = () => (row.dataset.kind = kind.value);
      kind.addEventListener("change", show);
      show();
      $("[data-remove]", row).addEventListener("click", () => row.remove());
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
  const finder = $("#finder");
  if (finder) {
    const input = $("input[name=q]", finder);
    const results = $("#results");
    const auto = $("#auto-add");
    const recent = $("#recent");
    let turn = 0;

    auto.checked = localStorage.getItem("auto-add") === "yes";
    auto.addEventListener("change", () => localStorage.setItem("auto-add", auto.checked ? "yes" : "no"));

    const ask = async (url, options = {}) => {
      const answer = await fetch(url, { ...options, headers: { "X-Fragment": "1" } });
      if (!answer.ok || answer.redirected) throw new Error(answer.status);
      return answer.text();
    };
    const say = (text) => {
      const line = document.createElement("p");
      line.textContent = text;
      results.replaceChildren(line);
    };

    const add = async (form) => {
      const button = $("button", form);
      if (button) button.disabled = true;
      try {
        const markup = await ask(form.action, { method: "POST", body: new FormData(form) });
        results.innerHTML = markup;
        const spine = $("template", results)?.content.firstElementChild;
        if (spine) recent.prepend(spine);
        $("#recent-area").hidden = false;
      } catch {
        say("That couldn't be added. Check your connection and try again.");
      }
      input.value = "";
      input.focus();
    };

    finder.addEventListener("submit", async (event) => {
      event.preventDefault();
      const query = input.value.trim();
      if (!query) return;
      const mine = ++turn;
      say("Looking…");
      try {
        const markup = await ask(`${finder.action}?q=${encodeURIComponent(query)}`);
        if (mine !== turn) return;
        results.innerHTML = markup;
        input.select();
        const certain = $("[data-certain] form[data-quick]", results);
        if (auto.checked && certain) await add(certain);
      } catch {
        if (mine === turn) say("The search didn't work. Check your connection and try again.");
      }
    });

    results.addEventListener("submit", (event) => {
      if (!event.target.matches("[data-quick]")) return;
      event.preventDefault();
      add(event.target);
    });
  }
}
