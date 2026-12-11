"use client";

import { lazy, Suspense, useEffect, useState } from 'react'
import { api } from './now/siteApi.js'
import { inScript, isUzbek, useI18n } from './now/siteI18n.jsx'
import WeatherIcon, { weatherKind } from './now/WeatherIcon.jsx'
import { useWords } from './now/words.js'
import './nowcard.css'

// the windows load only when opened
const WeatherModal = lazy(() => import('./now/WeatherModal.jsx'))
const HolidaysModal = lazy(() => import('./now/HolidaysModal.jsx'))

const ZONE = 'Asia/Tashkent'
const LOCALES = { ru: 'ru-RU', uz: 'uz-Latn-UZ', uzn: 'uz-Latn-UZ', uzc: 'uz-Cyrl-UZ', en: 'en-GB' }
const CITY = { ru: 'Ташкент', uz: 'Toshkent', uzn: 'Toşkent', uzc: 'Тошкент', en: 'Tashkent' }

/** Tashkent time, ticking once a second (only the minutes are shown, so it never lags a minute behind). */
export function useTashkentNow() {
  const [now, setNow] = useState(() => new Date())
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 1000)
    return () => clearInterval(timer)
  }, [])
  return now
}

export function formatClock(now) {
  return new Intl.DateTimeFormat('ru-RU', { timeZone: ZONE, hour: '2-digit', minute: '2-digit' }).format(now)
}

const UZ_DAYS = ['Yakshanba', 'Dushanba', 'Seshanba', 'Chorshanba', 'Payshanba', 'Juma', 'Shanba']
const UZ_MONTHS = ['yanvar', 'fevral', 'mart', 'aprel', 'may', 'iyun', 'iyul', 'avgust', 'sentabr', 'oktabr', 'noyabr', 'dekabr']

export function formatToday(now, language) {
  // Browsers do not know Uzbek dates well («M11 12, Thu»), so Uzbek is written out here: «Payshanba, 12-noyabr».
  if (isUzbek(language)) {
    const parts = Object.fromEntries(new Intl.DateTimeFormat('en-US', { timeZone: ZONE, weekday: 'short', day: 'numeric', month: 'numeric' })
      .formatToParts(now).map((part) => [part.type, part.value]))
    const weekday = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'].indexOf(parts.weekday)
    const text = `${UZ_DAYS[weekday]}, ${parts.day}-${UZ_MONTHS[parts.month - 1]}`
    return inScript(language, text)
  }
  const text = new Intl.DateTimeFormat(LOCALES[language] ?? 'ru-RU', { timeZone: ZONE, weekday: 'long', day: 'numeric', month: 'long' }).format(now)
  return text.charAt(0).toUpperCase() + text.slice(1)
}

/** Flag of Uzbekistan, simplified to read at 22 px: stripes, red fimbriations, crescent and stars. */
export function UzFlag() {
  return (
    <svg className="uz-flag" viewBox="0 0 30 15" width="24" height="12" aria-hidden="true">
      <rect width="30" height="5" fill="#0099b5" />
      <rect y="5" width="30" height="5" fill="#fff" />
      <rect y="10" width="30" height="5" fill="#1eb53a" />
      <rect y="4.7" width="30" height=".6" fill="#ce1126" />
      <rect y="9.7" width="30" height=".6" fill="#ce1126" />
      <circle cx="4.6" cy="2.5" r="1.8" fill="#fff" />
      <circle cx="5.3" cy="2.5" r="1.6" fill="#0099b5" />
      {[[8, 1.3], [9.6, 1.3], [11.2, 1.3], [8, 3.4], [9.6, 3.4], [11.2, 3.4]].map(([x, y]) => <circle key={`${x}-${y}`} cx={x} cy={y} r=".42" fill="#fff" />)}
    </svg>
  )
}

/** Weather, date and time in Tashkent, above the menu. A click on the weather opens the forecast, on the date the holidays. */
export default function NowCard({ folded }) {
  const { language } = useI18n()
  const { t } = useWords()
  const now = useTashkentNow()
  const [weather, setWeather] = useState(null)
  const [open, setOpen] = useState(null) // 'weather' | 'holidays'

  useEffect(() => {
    let alive = true
    const load = () => api('weather/').then((data) => alive && setWeather(data?.temp == null ? null : data)).catch(() => {})
    load()
    const timer = setInterval(load, 15 * 60 * 1000)
    return () => { alive = false; clearInterval(timer) }
  }, [])

  const [kind, label] = weatherKind(weather)
  const clock = formatClock(now)
  const today = formatToday(now, language)
  const close = () => setOpen(null)
  const windows = open && (
    <Suspense fallback={null}>
      {open === 'weather' ? <WeatherModal onClose={close} /> : <HolidaysModal onClose={close} />}
    </Suspense>
  )
  if (folded) {
    return (
      <>
        <button type="button" className="now-card folded" title={today} onClick={() => setOpen('holidays')}><strong>{clock}</strong></button>
        {windows}
      </>
    )
  }
  return (
    <section className={`now-card ${weather && !weather.day ? 'night' : ''}`} aria-label={CITY[language] ?? CITY.ru}>
      <button type="button" className="now-top" onClick={() => setOpen('weather')} title={`${t(label)} — ${t('Погода на 10 дней')}`}>
        {weather && <WeatherIcon kind={kind} size={30} />}
        <span className="now-place">
          <strong>{CITY[language] ?? CITY.ru}</strong>
          {weather && <span>{weather.temp > 0 ? '+' : ''}{weather.temp}°C · {t(label)}</span>}
        </span>
        <UzFlag />
      </button>
      <button type="button" className="now-bottom" onClick={() => setOpen('holidays')} title={t('Праздники и календарь')}>
        <span>{today}</span>
        <time>{clock}</time>
      </button>
      {windows}
    </section>
  )
}
