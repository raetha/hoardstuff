const { chromium } = require("playwright");
(async () => {
  const browser = await chromium.launch();
  const context = await browser.newContext({ viewport: { width: 1280, height: 1500 }, deviceScaleFactor: 2, colorScheme: "light" });
  const page = await context.newPage();
  await page.goto("http://localhost:8000/login/");
  await page.fill("[name=username]", "alex");
  await page.fill("[name=password]", "look-around");
  await page.press("[name=password]", "Enter");
  await page.waitForURL((url) => !url.pathname.startsWith("/login/"));
  await page.waitForTimeout(800);
  require("node:fs").mkdirSync("shots", { recursive: true });
  await page.screenshot({ path: "shots/readme-home.png" });
  await browser.close();
})();
