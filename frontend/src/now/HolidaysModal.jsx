import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import HolidayArt, { HolidayBackdrop, photoKey, themeOf } from './HolidayArt.jsx'
import { at, iso, upcomingHolidays } from './holidays.js'
import { PHOTO_CREDITS } from './photos.js'
import { useWords } from './words.js'
import './holidays.css'

/**
 * The holidays window (as in Face attendance): a carousel of the coming holidays over a photo, the days left
 * counting up, the month calendar with days off and working holidays, and the list of holidays for a year.
 */
const UZ_MONTHS = ['yanvar', 'fevral', 'mart', 'aprel', 'may', 'iyun', 'iyul', 'avgust', 'sentabr', 'oktabr', 'noyabr', 'dekabr']
const UZ_DAYS = ['Yakshanba', 'Dushanba', 'Seshanba', 'Chorshanba', 'Payshanba', 'Juma', 'Shanba']
const UZ_WEEK = ['Du', 'Se', 'Ch', 'Pa', 'Ju', 'Sh', 'Ya']
const SLIDE_MS = 6000
const still = () => !!window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
const capital = (s) => s.charAt(0).toUpperCase() + s.slice(1)

function useDates() {
  const { lang, locale, script } = useWords()
  const longDate = (s) => {
    const d = at(s)
    return lang === 'uz' ? script(`${d.getDate()}-${UZ_MONTHS[d.getMonth()]}`) : new Intl.DateTimeFormat(locale, { day: 'numeric', month: 'long' }).format(d)
  }
  const weekday = (s) => {
    const d = at(s)
    return capital(lang === 'uz' ? script(UZ_DAYS[d.getDay()]) : new Intl.DateTimeFormat(locale, { weekday: 'long' }).format(d))
  }
  const monthTitle = (d) => capital(lang === 'uz' ? script(`${capital(UZ_MONTHS[d.getMonth()])} ${d.getFullYear()}`)
    : new Intl.DateTimeFormat(locale, { month: 'long', year: 'numeric' }).format(d))
  const week = lang === 'uz' ? UZ_WEEK.map(script)
    : Array.from({ length: 7 }, (_, i) => new Intl.DateTimeFormat(locale, { weekday: 'short' }).format(new Date(2024, 0, 1 + i)))
  return { lang, longDate, weekday, monthTitle, week }
}

/** The number of days counts up from zero; without motion it is shown at once. */
function CountUp({ n }) {
  const [shown, setShown] = useState(() => (still() ? n : 0))
  useEffect(() => {
    if (still()) { setShown(n); return undefined }
    let frame = 0
    const start = performance.now()
    const span = Math.min(1400, 500 + n * 12)
    const tick = (now) => {
      const k = Math.min(1, (now - start) / span)
      setShown(Math.round(n * (1 - (1 - k) ** 3)))
      if (k < 1) frame = requestAnimationFrame(tick)
    }
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [n])
  return <b key={shown} className="hol-count-n">{shown}</b>
}

function NextCarousel({ slides, onOpen, onShow }) {
  const { t } = useWords()
  const { longDate, weekday } = useDates()
  const [i, setI] = useState(0)
  const paused = useRef(false)
  useEffect(() => {
    if (slides.length < 2 || still()) return undefined
    const id = window.setInterval(() => { if (!paused.current) setI((x) => (x + 1) % slides.length) }, SLIDE_MS)
    return () => window.clearInterval(id)
  }, [slides.length])
  const s = slides[Math.min(i, slides.length - 1)]
  useEffect(() => { onShow(s.icon) }, [s.key]) // eslint-disable-line react-hooks/exhaustive-deps
  const go = (d) => setI((x) => (x + d + slides.length) % slides.length)
  return (
    <div className="hol-carousel" onMouseEnter={() => { paused.current = true }} onMouseLeave={() => { paused.current = false }}>
      <div key={s.key} className="hol-next holiday" role="button" tabIndex={0} onClick={() => onOpen(s.date)} onKeyDown={(e) => e.key === 'Enter' && onOpen(s.date)}>
        <HolidayArt icon={s.icon} className="hol-scene" />
        <div className="hol-count"><span className="hol-count-face"><CountUp n={s.days} /><small>{t('дн.')}</small></span></div>
        <div className="hol-next-link"><small>{t(s.label)}</small><b>{s.title}</b><span>{longDate(s.date)} · {weekday(s.date)}</span></div>
      </div>
      {slides.length > 1 && (
        <div className="hol-dots">
          <button type="button" onClick={() => go(-1)} aria-label={t('Назад')}>‹</button>
          {slides.map((x, k) => <button key={x.key} type="button" className={k === i ? 'on' : ''} onClick={() => setI(k)} aria-label={x.title} />)}
          <button type="button" onClick={() => go(1)} aria-label={t('Вперёд')}>›</button>
        </div>
      )}
    </div>
  )
}

function MonthCalendar({ today, picked, onPick, holidays }) {
  const { t } = useWords()
  const { longDate, weekday, monthTitle, week } = useDates()
  const [month, setMonth] = useState(() => { const d = at(picked); return new Date(d.getFullYear(), d.getMonth(), 1) })
  useEffect(() => { const d = at(picked); setMonth(new Date(d.getFullYear(), d.getMonth(), 1)) }, [picked])
  const byDay = {}
  holidays.forEach((h) => { (byDay[h.date] ||= []).push(h) })
  const first = (month.getDay() + 6) % 7
  const days = new Date(month.getFullYear(), month.getMonth() + 1, 0).getDate()
  const cells = [...Array(first).fill(null), ...Array.from({ length: days }, (_, i) => new Date(month.getFullYear(), month.getMonth(), i + 1))]
  const title = monthTitle(month)
  const shift = (n) => setMonth(new Date(month.getFullYear(), month.getMonth() + n, 1))
  const chosen = byDay[picked]
  return (
    <section className="hol-cal">
      <div className="hol-cal-head">
        <button type="button" onClick={() => shift(-1)} aria-label={t('Предыдущий месяц')}>‹</button>
        <b key={title} className="hol-cal-title">{title}</b>
        <button type="button" onClick={() => shift(1)} aria-label={t('Следующий месяц')}>›</button>
      </div>
      <div className="hol-cal-grid" key={iso(month)}>
        {week.map((w, i) => <span key={w} className={`hol-cal-wd ${i >= 5 ? 'weekend' : ''}`}>{w}</span>)}
        {cells.map((d, i) => {
          if (!d) return <span key={`e${i}`} />
          const key = iso(d)
          const ev = byDay[key]
          const rest = ev?.some((h) => h.rest)
          const work = !!ev?.length && !rest
          const cls = ['hol-cal-day', i % 7 >= 5 ? 'weekend' : '', rest ? 'rest' : '', work ? 'work' : '',
            key === today ? 'today' : '', key === picked ? 'picked' : ''].filter(Boolean).join(' ')
          return (
            <button key={key} type="button" className={cls} style={{ '--i': i }} onClick={() => onPick(key)}
              title={(ev || []).map((h) => h.title).join('\n') || undefined}>
              <b>{d.getDate()}</b>
              {ev?.[0] && <i aria-hidden="true">{ev[0].icon}</i>}
            </button>
          )
        })}
      </div>
      <div className="hol-legend">
        <span><i className="rest" />{t('Выходной — не работаем')}</span>
        <span><i className="work" />{t('Рабочий день — праздник отмечается, но работаем')}</span>
      </div>
      <div className="hol-cal-info" key={picked}>
        <b>{longDate(picked)} · {weekday(picked)}</b>
        {!chosen && <small>{at(picked).getDay() % 6 === 0 ? t('Выходной день (суббота или воскресенье)') : t('Обычный рабочий день')}</small>}
        {chosen?.map((h) => (
          <div key={h.title} className="hol-cal-ev">
            <span aria-hidden="true">{h.icon}</span>
            <span><b>{h.title}</b>{h.tentative && <small>{t('дата уточняется')}</small>}</span>
            <span className={`hol-badge ${h.rest ? 'rest' : 'work'}`}>{h.rest ? t('Выходной') : t('Рабочий день')}</span>
          </div>
        ))}
      </div>
    </section>
  )
}

const Confetti = () => (
  <span className="hol-confetti" aria-hidden="true">
    {Array.from({ length: 28 }, (_, i) => <i key={i} style={{ '--i': i }} />)}
  </span>
)

export default function HolidaysModal({ onClose }) {
  const { t, lang, script } = useWords()
  const { longDate, weekday } = useDates()
  const today = new Date()
  const todayIso = iso(today)
  const [tab, setTab] = useState('calendar')
  const [picked, setPicked] = useState(todayIso)
  const [scene, setScene] = useState('')
  const openDay = (day) => { setPicked(day); setTab('calendar') }
  useEffect(() => {
    const esc = (e) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', esc)
    return () => window.removeEventListener('keydown', esc)
  }, [onClose])

  const holidays = upcomingHolidays(today, lang).map((h) => ({ ...h, title: script(h.title) }))
  const todayHolidays = holidays.filter((h) => h.daysLeft === 0)
  const next = holidays.find((h) => h.daysLeft > 0 && h.rest)
  const slides = [
    ...(next ? [{ key: `h${next.date}`, date: next.date, days: next.daysLeft, title: next.title, icon: next.icon, label: 'До ближайшего выходного' }] : []),
    ...holidays.filter((h) => h.daysLeft > 0 && h !== next)
      .map((h) => ({ key: `h${h.date}`, date: h.date, days: h.daysLeft, title: h.title, icon: h.icon, label: 'До праздника' })),
  ].slice(0, 8)
  const key = photoKey(scene)
  const credit = PHOTO_CREDITS[key]
  const left = (n) => (n === 0 ? t('Сегодня') : n === 1 ? t('Завтра') : t('через {n} дн.', { n }))

  return createPortal(
    <div className="hol-root modal-backdrop hol-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="hol" role="dialog" aria-modal="true" aria-label={t('Праздники и календарь')}>
        <button type="button" className="hol-close" onClick={onClose} aria-label={t('Закрыть')}>×</button>
        <section className={`hol-hero ${todayHolidays.length ? 'celebrate' : ''} ${scene ? `theme-${themeOf(scene)} photo` : ''}`}>
          {scene && <HolidayBackdrop key={scene} icon={scene} photo={`/static/holidays/${key}.jpg`} />}
          {scene && credit && <a className="hol-credit" href={credit.url} target="_blank" rel="noreferrer">{t('Фото')}: {credit.author} · {credit.license}</a>}
          {todayHolidays.length > 0 && <Confetti />}
          <div className="hol-today"><b>{longDate(todayIso)}</b><span>{weekday(todayIso)}</span></div>
          {todayHolidays.map((h) => (
            <div key={h.title} className="hol-now"><HolidayArt icon={h.icon} className="hol-emoji" />
              <div><small>{t('Сегодня праздник')}</small><b>{h.title}</b></div>
              <span className={`hol-badge ${h.rest ? 'rest' : 'work'}`}>{h.rest ? t('Выходной') : t('Рабочий день')}</span></div>
          ))}
          {slides.length > 0 && <NextCarousel slides={slides} onOpen={openDay} onShow={setScene} />}
        </section>

        <div className="hol-tabs" role="tablist">
          {[['calendar', 'Календарь'], ['holidays', 'Праздники']].map(([k, label]) => (
            <button key={k} type="button" role="tab" aria-selected={tab === k} className={tab === k ? 'on' : ''} onClick={() => setTab(k)}>
              {t(label)}{k === 'holidays' && <em>{holidays.length}</em>}
            </button>
          ))}
        </div>

        {tab === 'calendar' && <MonthCalendar today={todayIso} picked={picked} onPick={setPicked} holidays={holidays} />}

        {tab === 'holidays' && (
          <section className="hol-list">
            {holidays.map((h, i) => (
              <div key={h.date + h.title} className={`hol-row ${h.rest ? 'is-rest' : 'is-work kind-observance'} ${h.daysLeft === 0 ? 'today' : ''}`} style={{ '--i': i }}
                role="button" tabIndex={0} onClick={() => openDay(h.date)} onKeyDown={(e) => e.key === 'Enter' && openDay(h.date)}>
                <span className="hol-art" aria-hidden="true">{h.icon}</span>
                <span className="hol-date"><b>{at(h.date).getDate()}</b><small>{longDate(h.date).replace(/^\d+[-\s]?/, '')}</small></span>
                <span className="hol-title"><b>{h.title}</b><small>{weekday(h.date)}{h.tentative ? ` · ${t('дата уточняется')}` : ''}</small></span>
                <span className="hol-side">
                  <span className={`hol-badge ${h.rest ? 'rest' : 'work'}`}>{h.rest ? t('Выходной') : t('Рабочий день')}</span>
                  <span className="hol-left">{left(h.daysLeft)}</span>
                </span>
              </div>
            ))}
            <p className="hol-note">{t('Даты хайитов — ориентировочные, точную дату объявляет указ.')}</p>
          </section>
        )}
      </div>
    </div>,
    document.body,
  )
}
