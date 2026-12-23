// Looks after the offline copy: a list of things that this browser keeps if someone asked for it. Every page has
// this, so that the copy stays fresh while they are signed in and goes as soon as they aren't.
window.offlineCopy = (() => {
  const COPY = "offline-copy";
  const PAGE = "/offline/";
  const LIST = "/offline/copy/";
  const FRESH = 60 * 60 * 1000;
  const OLDEST = 30 * 24 * 60 * 60 * 1000; // a copy that hasn't reached the server for this long deletes itself

  // Browsers only have these over https and at localhost.
  const possible = "caches" in window && "serviceWorker" in navigator;

  // Whose copy this is and when it was made: {person, saved}, or null.
  const about = () => {
    try {
      return JSON.parse(localStorage.getItem(COPY));
    } catch {
      return null;
    }
  };

  const drop = async () => {
    if (!possible) return;
    localStorage.removeItem(COPY);
    await caches.delete(COPY);
    await (await navigator.serviceWorker.getRegistration("/"))?.unregister();
  };

  const get = async (address) => {
    const answer = await fetch(address, { cache: "no-store", signal: AbortSignal.timeout(60000) });
    if (answer.status !== 401 && (!answer.ok || answer.redirected)) throw new Error(`${address}: ${answer.status}`);
    return answer;
  };

  // Fetches everything anew. Returns false when the server says nobody is signed in here any more.
  const update = async ({ first = false } = {}) => {
    const answer = await get(LIST);
    if (answer.status === 401) {
      await drop();
      return false;
    }
    const { person, files } = await answer.clone().json();
    const page = await get(PAGE);
    if (page.status === 401) throw new Error("no page");
    // Signed out in another tab meanwhile.
    if (!first && !about()) return false;
    const cache = await caches.open(COPY);
    const wanted = new Set([PAGE, LIST, ...files]);
    for (const file of files) {
      // With a hash in its name a file never changes.
      if (!/\.[0-9a-f]{12}\./.test(file) || !(await cache.match(file, { ignoreVary: true }))) await cache.put(file, await get(file));
    }
    await cache.put(LIST, answer);
    await cache.put(PAGE, page);
    for (const { url } of await cache.keys()) {
      if (!wanted.has(new URL(url).pathname)) await cache.delete(url);
    }
    localStorage.setItem(COPY, JSON.stringify({ person, saved: Date.now() }));
    await navigator.serviceWorker.register("/worker.js");
    return true;
  };

  const start = async () => {
    try {
      await update({ first: true });
    } catch (error) {
      await drop();
      throw error;
    }
    // Asks the browser not to clear it away when space runs short. It may say no.
    navigator.storage?.persist?.();
  };

  const tooOld = () => Date.now() - (about()?.saved ?? 0) > OLDEST;

  const things = async () => (await caches.match(LIST, { cacheName: COPY, ignoreVary: true }))?.json();

  if (possible) {
    const { person, nobody } = document.body.dataset;
    const mine = about();
    if (nobody !== undefined || (mine && person && String(mine.person) !== person)) drop();
    // The page that shows the copy does this itself, and says so.
    else if (mine && person && Date.now() - mine.saved > FRESH && !document.getElementById("offline")) {
      update().catch(() => {});
    }
  }

  return { possible, about, start, update, drop, tooOld, things };
})();
