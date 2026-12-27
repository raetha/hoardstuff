// Opens every kind of page of a running HoardStuff in a browser and says what is wrong with it: errors of our scripts,
// what the page policy stops, pages wider than the screen, what overlaps at the top, buttons whose words don't fit,
// what axe-core finds, and what would sound wrong in a screen reader but isn't against any rule.
// It only looks and never sends a form. Needs Playwright with Chromium, and axe-core.
//
//   python manage.py demo && python manage.py runserver
//   node scripts/check_pages.js node_modules/axe-core/axe.min.js [http://localhost:8000]
const fs = require("node:fs");
const { chromium } = require("playwright");

const axe = fs.readFileSync(process.argv[2], "utf8");
const site = new URL(process.argv[3] ?? "http://localhost:8000");
const PEOPLE = ["alex", "robin"];
const PASSWORD = "look-around";
const PACKAGES = `${__dirname}/../hoardstuff/packages/included/themes`;
const THEMES = { hoardstuff: "", contrast: "" }; // the style attribute of each
for (const name of fs.readdirSync(PACKAGES)) {
  const { light, dark } = JSON.parse(fs.readFileSync(`${PACKAGES}/${name}/theme.json`));
  THEMES[name] = Object.keys(light).map((color) => `--${color}:light-dark(${light[color]},${dark[color]})`).join(";");
}
const SCREENS = [
  { width: 1280 }, { width: 390 }, { width: 320 },
  { width: 1280, text: 32 }, { width: 390, text: 32 }, // someone who set text at 200% in their browser
];
const SKIP = /^\/(logout|worker\.js|words\/|media\/|static\/)|\/(cover|files)\/|\.(png|webp|jpg|pdf|zip|csv|json|xlsx)$|[?&]format=/;
const TABS = 2; // at the same time, for each person
const OF_A_KIND = 2; // pages of each kind
const OF_THINGS = 20; // things and collections, which differ by type

const kind = ({ pathname, searchParams }) => {
  // Any filters make the same page.
  const names = /^\/(search|several)\//.test(pathname) ? "" : [...new Set(searchParams.keys())].sort();
  return `${pathname.replace(/(marketplace\/)(?!add\/)[\w-]+/, "$1P").replace(/\d+/g, "N").replace(/[\w-]{20,}/g, "T")}?${names}`;
};

async function signedIn(name, { width, text }) {
  const args = text ? [`--blink-settings=defaultFontSize=${text}`] : [];
  const browser = await chromium.launch({ args });
  const context = await browser.newContext({ viewport: { width, height: 900 }, hasTouch: width < 500, serviceWorkers: "block" });
  const page = await context.newPage();
  await page.goto(new URL("/login/", site).href);
  await page.fill("[name=username]", name);
  await page.fill("[name=password]", PASSWORD);
  await page.press("[name=password]", "Enter");
  await page.waitForURL((url) => !url.pathname.startsWith("/login/"));
  return { browser, page };
}

// Every kind of page that the links lead to.
async function crawl(name) {
  const { browser, page } = await signedIn(name, SCREENS[0]);
  const found = [];
  const [queue, seen, counts] = [["/"], new Set(["/"]), new Map()];
  while (queue.length) {
    const path = queue.shift();
    const answer = await page.goto(new URL(path, site).href).catch(() => null); // a download
    if (!answer?.headers()["content-type"]?.includes("html")) continue;
    found.push(path);
    for (const href of await page.$$eval("a[href]", (links) => links.map((link) => link.href))) {
      const url = new URL(href);
      const next = url.pathname + url.search;
      if (url.origin !== site.origin || seen.has(next) || SKIP.test(next)) continue;
      seen.add(next);
      const which = kind(url);
      const count = counts.get(which) ?? 0;
      counts.set(which, count + 1);
      if (count < (/^\/(items|collections)\/N\/\?$/.test(which) ? OF_THINGS : OF_A_KIND)) queue.push(next);
    }
  }
  await browser.close();
  return found;
}

// What doesn't fit on the screen.
const tooWide = () => {
  const said = [];
  if (document.documentElement.scrollWidth > innerWidth) said.push(`wider than the screen by ${document.documentElement.scrollWidth - innerWidth}`);
  for (const one of document.querySelectorAll(".btn, button")) {
    if (one.checkVisibility() && one.scrollWidth > one.clientWidth + 3) said.push(`doesn't fit in its button: ${one.textContent.trim()}`);
  }
  return said;
};

// What a screen reader would leave out, or read in a way that nobody understands.
const soundsWrong = () => {
  const said = [];
  const short = (one) => one.outerHTML.replace(/\d+/g, "N").slice(0, 120);
  const seen = (selector) => [...document.querySelectorAll(selector)].filter((one) => one.checkVisibility() && !one.closest("[aria-hidden=true]"));
  const words = (one) => (one.getAttribute("aria-labelledby")?.split(" ").map((id) => document.getElementById(id)?.textContent).join(" ") ?? one.getAttribute("aria-label") ?? one.textContent).replace(/\s+/g, " ").trim();
  for (const table of seen("table")) {
    if (!table.matches("[aria-label], [aria-labelledby]") && !table.caption) said.push(`table without a name: ${short(table)}`);
    if ([...table.querySelectorAll("tbody tr")].some((row) => !row.querySelector("th[scope=row]"))) said.push(`table whose rows have no heading: ${short(table)}`);
  }
  for (const help of seen("small[id], input + small, select + small, textarea + small")) {
    const field = help.previousElementSibling;
    if (field?.matches("input:not([type=hidden]), select, textarea") && !field.getAttribute("aria-describedby")) said.push(`field that isn't tied to its help: ${short(field)}`);
  }
  for (const problem of seen(".errorlist[id]")) {
    if (problem.textContent.trim() && !document.querySelector(`[aria-describedby~="${CSS.escape(problem.id)}"]`)) said.push(`error that isn't tied to its field: ${short(problem)}`);
  }
  for (const picture of seen("svg")) {
    if (!picture.matches("[aria-label], [aria-labelledby]") && !picture.closest("[role=img]")) said.push(`drawing without a name: ${short(picture)}`);
  }
  // What is said in a place that was hidden until then isn't noticed.
  for (const place of document.querySelectorAll("[role=status][hidden], [aria-live][hidden]")) said.push(`hidden place for messages: ${short(place)}`);
  if (document.querySelector("meta[http-equiv=refresh]")) said.push("the page loads itself again, and a screen reader starts over");
  // Someone who goes from button to button hears only their names. A group with a name is said before what is in it, and
  // a description after the name.
  const names = seen("main button").filter((one) => !one.closest("[role=group]") && !one.hasAttribute("aria-describedby")).map(words);
  for (const name of new Set(names.filter((name, i) => names.indexOf(name) !== i))) said.push(`several buttons with the name: ${name}`);
  for (const one of seen("main :is(a, button, h1, h2, h3, h4, summary)")) {
    if (one.hasAttribute("aria-label")) continue;
    const parts = [...one.childNodes].filter((part) => (part.nodeType === 1 ? part.checkVisibility() && part.textContent : part.nodeType === 3 && part.data));
    parts.slice(1).forEach((part, i) => {
      const inline = [parts[i], part].every((side) => side.nodeType === 3 || getComputedStyle(side).display.startsWith("inline"));
      if (inline && /[\p{L}\p{N}]$/u.test(parts[i].textContent) && /^[\p{L}\p{N}]/u.test(part.textContent)) said.push(`words that run together: ${short(one)}`);
    });
  }
  return said;
};

// What lies on top of something else at the top of the page, which differs by a few pixels of width.
const onTop = () => {
  const parts = [...document.querySelectorAll(".bar :is(.logo, input, .to-scan, nav > a, summary)")];
  const boxes = parts.map((part) => [part.textContent.trim() || part.id || part.className, part.getBoundingClientRect()]);
  return boxes.flatMap(([name, a], i) => boxes.slice(i + 1)
    .filter(([, b]) => a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1)
    .map(([other]) => `at the top of the page, ${name} and ${other} overlap`));
};

const judge = async (whole) => {
  const { violations } = await axe.run(document, whole ? {} : { runOnly: ["color-contrast"] });
  return violations.map(({ id, nodes }) => `${id}: ${nodes[0].html.replace(/\d+/g, "N").slice(0, 120)}`);
};

const wrong = new Map(); // what is wrong, and where it was seen first

async function lookAtTheTop(text) {
  const { browser, page } = await signedIn(PEOPLE[0], { width: 320, text });
  for (let width = 320; width <= 1500; width += 10) {
    await page.setViewportSize({ width, height: 900 });
    for (const what of await page.evaluate(onTop)) if (!wrong.has(what)) wrong.set(what, `${width} pixels${text ? ", large text" : ""}`);
  }
  await browser.close();
}

async function look(name, screen, paths) {
  const { browser, page: first } = await signedIn(name, screen);
  const left = [...paths];
  const tab = async () => {
    const page = await first.context().newPage();
    let where = "";
    const tell = (what) => wrong.has(what) || wrong.set(what, where);
    page.on("pageerror", (error) => tell(`script: ${error.message}`));
    page.on("console", (message) => message.type() === "error" && tell(`console: ${message.text()}`));
    while (left.length) {
      const path = left.shift();
      where = `${path} (${name}, ${screen.width}${screen.text ? ", large text" : ""})`;
      const answer = await page.goto(new URL(path, site).href);
      if (answer.status() >= 400) tell(`answers ${answer.status()}: ${path}`);
      (await page.evaluate(tooWide)).forEach(tell);
      if (screen.text) continue;
      await page.evaluate(axe);
      (await page.evaluate(judge, true)).forEach(tell);
      if (screen !== SCREENS[0]) continue; // the words, and the colours are the same on every screen
      (await page.evaluate(soundsWrong)).forEach(tell);
      for (const [theme, style] of Object.entries(THEMES)) for (const mode of ["light", "dark"]) {
        await page.evaluate(([theme, mode, style]) => {
          Object.assign(document.documentElement.dataset, { theme, mode });
          document.documentElement.style.cssText = style;
          document.getAnimations().forEach((one) => one.cancel());
        }, [theme, mode, style]);
        (await page.evaluate(judge, false)).forEach((what) => tell(`${what} [${theme}, ${mode}]`));
      }
    }
  };
  await Promise.all(Array.from({ length: TABS }, tab));
  await browser.close();
  console.log(`${name}, ${screen.width} pixels${screen.text ? ", large text" : ""}: ${paths.length} pages`);
}

(async () => {
  const found = await Promise.all(PEOPLE.map(crawl));
  console.log(`${found.map((paths) => paths.length).join(" and ")} pages`);
  await Promise.all([lookAtTheTop(), lookAtTheTop(32)]);
  for (const screen of SCREENS) await Promise.all(PEOPLE.map((name, i) => look(name, screen, found[i])));
  for (const [what, where] of wrong) console.log(`${where}\n    ${what}`);
  console.log(wrong.size ? `${wrong.size} to look at` : "Nothing wrong");
  process.exitCode = wrong.size ? 1 : 0;
})();
