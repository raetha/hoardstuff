// Shows the offline copy when the server can't be reached. It is only here in browsers that keep a copy: see
// static/keep.js. Without a copy it does nothing.
const COPY = "offline-copy";
const PAGE = "/offline/";
const PATIENCE = 2500; // before asking whether the server is there at all, and how long that may take

addEventListener("install", () => skipWaiting());
addEventListener("activate", (event) => event.waitUntil(clients.claim()));

const kept = (address) => caches.match(address, { cacheName: COPY, ignoreVary: true });

// Away from home without a VPN, a home address doesn't fail but stays silent for minutes. A page that is only
// slow, such as one that looks something up, gets all the time it needs.
const orUnreachable = async (answer) => {
  await new Promise((done) => setTimeout(done, PATIENCE));
  const alive = await fetch("/health/", { cache: "no-store", signal: AbortSignal.timeout(PATIENCE) });
  if (!alive.ok) throw new Error("the server is down");
  return answer;
};

// What a proxy or tunnel says when HoardStuff behind it doesn't answer. HoardStuff itself never says these.
const isDown = ({ status }) => (status >= 502 && status <= 504) || (status >= 520 && status <= 530);

const page = async (request) => {
  const copy = await kept(PAGE);
  if (!copy) return fetch(request);
  const answer = fetch(request);
  answer.catch(() => {}); // it may still fail after the copy is shown
  try {
    const got = await Promise.race([answer, orUnreachable(answer)]);
    return isDown(got) ? copy : got;
  } catch {
    return copy;
  }
};

addEventListener("fetch", (event) => {
  const { request } = event;
  const { origin, pathname } = new URL(request.url);
  if (request.method !== "GET" || origin !== location.origin) return;
  if (request.mode === "navigate") event.respondWith(page(request));
  // A changed file has another name, so one that is kept is right.
  else if (/^\/(static|site)\//.test(pathname)) event.respondWith(kept(request).then((file) => file ?? fetch(request)));
  // What the scripts say keeps its name when it changes, so the kept one is only for when there is no server.
  else if (pathname.startsWith("/words/")) event.respondWith(fetch(request).catch(async () => (await kept(request)) ?? Response.error()));
});
