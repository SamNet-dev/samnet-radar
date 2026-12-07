// Example: Safe browser/Node overhead traffic poller with timeout + HTTP 429 handling.
// Attribution: Data by SamNet Radar (https://www.samnet.dev/radar/) - CC BY 4.0

async function fetchOverheadDfw() {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 4000);

  try {
    const res = await fetch(
      "https://www.samnet.dev/radar/api/v1/live?airborne_only=true&limit=25",
      { signal: controller.signal, cache: "no-store" }
    );

    if (res.status === 429) {
      console.warn("SamNet Radar API rate limit reached; slowing down polling.");
      return null;
    }
    if (!res.ok) throw new Error(`HTTP ${res.status}`);

    const data = await res.json();
    console.log(`${data.airborne_in_range} aircraft airborne over DFW`, data.aircraft);
    return data;
  } catch (err) {
    console.warn("SamNet Radar temporarily unavailable:", err.message);
    return null;
  } finally {
    clearTimeout(timeout);
  }
}

// Poll no faster than every 5 seconds
fetchOverheadDfw();
setInterval(fetchOverheadDfw, 5000);
