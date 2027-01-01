const fs = require("node:fs");
const { chromium } = require("playwright");
const looks = JSON.parse(fs.readFileSync("looks.json", "utf8"));
const site = "http://localhost:8000";
(async () => {
  const browser = await chromium.launch();
  fs.mkdirSync("shots", { recursive: true });
  for (const [width, scheme] of [[1280, "light"], [390, "light"], [1280, "dark"], [390, "dark"]]) {
    const context = await browser.newContext({ viewport: { width, height: 900 }, colorScheme: scheme, hasTouch: width < 500, serviceWorkers: "block" });
    const page = await context.newPage();
    page.on("pageerror", (error) => console.log("ERROR", width, scheme, page.url(), error.message));
    await page.goto(`${site}/login/`);
    await page.fill("[name=username]", "alex");
    await page.fill("[name=password]", "look-around");
    await page.press("[name=password]", "Enter");
    await page.waitForURL((url) => !url.pathname.startsWith("/login/"));
    for (const [name, path] of Object.entries(looks)) {
      const answer = await page.goto(site + path);
      await page.waitForTimeout(400);
      const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      console.log(answer.status(), width, scheme, name, path, wide > 0 ? `WIDER by ${wide}` : "");
      await page.screenshot({ path: `shots/${name}-${width}-${scheme}.jpg`, type: "jpeg", quality: 60, fullPage: true });
      if (name === "place" && scheme === "light") {
        const button = page.getByText("Add a place inside").first();
        console.log("button", await button.count());
        if (await button.count()) { await button.click(); await page.waitForTimeout(700); await page.screenshot({ path: `shots/place-popup-${width}.jpg`, type: "jpeg", quality: 60 }); }
      }
    }
    await context.close();
  }
  const context = await browser.newContext({ viewport: { width: 1280, height: 1500 }, deviceScaleFactor: 2, colorScheme: "light" });
  await browser.close();
})();
