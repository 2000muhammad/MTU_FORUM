(() => {
  'use strict';

  const widgets = document.querySelectorAll('[data-clock-weather]');
  if (!widgets.length) return;

  const siteLang = (document.documentElement.lang || 'ru').toLowerCase();
  const locale = { 'uz-new': 'uz', 'uz-cyrl': 'uz-Cyrl' }[siteLang] || siteLang;
  const timeZone = 'Asia/Tashkent';

  const svg = (body) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${body}</svg>`;
  const cloud = '<path d="M7 18h10a4 4 0 0 0 .6-7.95A6 6 0 0 0 6.1 11.6 3.3 3.3 0 0 0 7 18Z"/>';
  const icons = {
    sun: svg('<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>'),
    moon: svg('<path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5Z"/>'),
    cloud: svg(cloud),
    fog: svg('<path d="M7 14h10a4 4 0 0 0 .6-7.95A6 6 0 0 0 6.1 7.6 3.3 3.3 0 0 0 7 14ZM5 18h14M8 21h8"/>'),
    rain: svg('<path d="M7 15h10a4 4 0 0 0 .6-7.95A6 6 0 0 0 6.1 8.6 3.3 3.3 0 0 0 7 15ZM8 18l-1 3M12 18l-1 3M16 18l-1 3"/>'),
    snow: svg('<path d="M7 15h10a4 4 0 0 0 .6-7.95A6 6 0 0 0 6.1 8.6 3.3 3.3 0 0 0 7 15ZM8 19h.01M12 21h.01M16 19h.01"/>'),
    storm: svg('<path d="M7 15h10a4 4 0 0 0 .6-7.95A6 6 0 0 0 6.1 8.6 3.3 3.3 0 0 0 7 15ZM13 16l-3 4h4l-2 3"/>'),
  };
  const iconFor = (code, isDay) => {
    if (code === 0) return isDay ? icons.sun : icons.moon;
    if (code <= 3) return icons.cloud;
    if (code === 45 || code === 48) return icons.fog;
    if ((code >= 71 && code <= 77) || code === 85 || code === 86) return icons.snow;
    if (code >= 95) return icons.storm;
    if (code >= 51) return icons.rain;
    return icons.cloud;
  };

  const format = (options, lang) => {
    try { return new Intl.DateTimeFormat(lang, { timeZone, ...options }).format(new Date()); }
    catch (_) { return new Intl.DateTimeFormat('ru', { timeZone, ...options }).format(new Date()); }
  };

  const tick = () => {
    const time = format({ hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }, 'ru');
    const date = format({ weekday: 'short', day: 'numeric', month: 'short' }, locale);
    widgets.forEach((widget) => {
      widget.querySelector('[data-cw-time]').textContent = time;
      widget.querySelector('[data-cw-date]').textContent = date;
    });
  };

  const loadWeather = async () => {
    try {
      const response = await fetch('/api/public/weather/', { headers: { Accept: 'application/json' } });
      if (!response.ok) return;
      const data = await response.json();
      widgets.forEach((widget) => {
        const box = widget.querySelector('[data-cw-weather]');
        if (data.temp == null) { box.hidden = true; return; }
        const t = data.temp;
        box.querySelector('[data-cw-icon]').innerHTML = iconFor(data.code, data.day);
        box.querySelector('[data-cw-temp]').textContent = `${t > 0 ? '+' : ''}${t}°`;
        box.hidden = false;
      });
      tick();
    } catch (_) { /* the clock keeps working without weather */ }
  };

  tick();
  window.setInterval(tick, 1000);
  loadWeather();
  window.setInterval(loadWeather, 15 * 60 * 1000);
})();
