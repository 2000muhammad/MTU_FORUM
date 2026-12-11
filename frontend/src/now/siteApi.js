// Weather endpoints of this site: /api/public/weather/ and /api/public/weather/forecast/.
export const api = (path) =>
  fetch(`/api/public/${path}`, { headers: { Accept: "application/json" }, credentials: "same-origin" }).then((response) => {
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return response.json();
  });
