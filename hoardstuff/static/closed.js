// Waits until HoardStuff answers again, and then opens the page that data-next names, or this one.
// While a backup is put back every page answers 503, and between that and the start nothing answers at all.
{
  const next = document.querySelector("[data-next]")?.dataset.next || location.href;
  const look = async () => {
    try {
      const answer = await fetch(next, {
        cache: "no-store",
        redirect: "manual",
        headers: { "X-Only-Looking": "1" }, // what there is to say is for the page that opens then
        signal: AbortSignal.timeout(10000),
      });
      if (![502, 503, 504].includes(answer.status)) {
        location.replace(next);
        return;
      }
    } catch {
      // It isn't there yet.
    }
    setTimeout(look, 2000);
  };
  setTimeout(look, 3000);
}
