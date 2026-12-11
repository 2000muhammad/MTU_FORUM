import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { api } from './siteApi.js'
import WeatherIcon, { weatherKind } from './WeatherIcon.jsx'
import { useWords } from './words.js'

const UZ_DAYS = ['Yakshanba', 'Dushanba', 'Seshanba', 'Chorshanba', 'Payshanba', 'Juma', 'Shanba']
const UZ_MONTHS = ['yan', 'fev', 'mar', 'apr', 'may', 'iyn', 'iyl', 'avg', 'sen', 'okt', 'noy', 'dek']
const WINDS = ['С', 'СВ', 'В', 'ЮВ', 'Ю', 'ЮЗ', 'З', 'СЗ'] // where the wind blows from
const plus = (n) => (n == null ? '—' : `${n > 0 ? '+' : ''}${n}°`)
// UV level on the WHO scale
const uvLevel = (uv) => (uv < 3 ? 'низкий' : uv < 6 ? 'умеренный' : uv < 8 ? 'высокий' : uv < 11 ? 'очень высокий' : 'экстремальный')
const HOUR_W = 74 // width of an hour cell with its gap: the temperature curve is drawn on it

/** Temperature curve over the hours: points at the centres of the cells, filled under the line. */
function TempCurve({ hours }) {
  const temps = hours.map((h) => h.temp ?? 0)
  const lo = Math.min(...temps)
  const hi = Math.max(...temps)
  const y = (v) => 38 - ((v - lo) / Math.max(hi - lo, 1)) * 30
  const pts = temps.map((v, i) => [i * HOUR_W + HOUR_W / 2 - 3, y(v)])
  const line = pts.map(([x, yy], i) => `${i ? 'L' : 'M'}${x.toFixed(1)} ${yy.toFixed(1)}`).join(' ')
  const width = hours.length * HOUR_W
  return (
    <svg className="wxm-curve" width={width} height="46" viewBox={`0 0 ${width} 46`} aria-hidden="true">
      <defs>
        <linearGradient id="wxm-fill" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#f59e0b" stopOpacity=".35" /><stop offset="1" stopColor="#f59e0b" stopOpacity="0" /></linearGradient>
      </defs>
      <path d={`${line} L${pts.at(-1)[0]} 46 L${pts[0][0]} 46 Z`} fill="url(#wxm-fill)" />
      <path className="wxm-curve-line" d={line} fill="none" stroke="#f59e0b" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
      {pts.map(([x, yy], i) => <circle key={i} cx={x} cy={yy} r={i === 0 ? 4 : 2.6} fill={i === 0 ? '#f97316' : '#fff'} stroke="#f59e0b" strokeWidth="1.6" />)}
    </svg>
  )
}

/** The «now» background by the weather: sun rays, stars, drifting clouds, rain or snow (all CSS, .wxm-* in weather.css). */
function Scene({ kind }) {
  const many = (n, cls) => Array.from({ length: n }, (_, i) => <i key={i} className={cls} style={{ '--i': i }} />)
  return (
    <div className={`wxm-scene wxm-${kind}`} aria-hidden="true">
      {(kind === 'sun' || kind === 'partly') && <span className="wxm-glow" />}
      {(kind === 'moon' || kind === 'partly-night') && many(14, 'wxm-star')}
      {['partly', 'partly-night', 'cloud', 'fog', 'rain', 'storm', 'snow'].includes(kind) && many(3, 'wxm-cloud')}
      {kind === 'fog' && many(4, 'wxm-mist')}
      {(kind === 'rain' || kind === 'storm') && many(26, 'wxm-rain')}
      {kind === 'snow' && many(22, 'wxm-snow')}
      {kind === 'storm' && <span className="wxm-flash" />}
    </div>
  )
}

/** The weather window (a click on the weather in the card): now, by the hour for a day, and 10 days. */
export default function WeatherModal({ onClose }) {
  const { t, lang, locale, script } = useWords()
  const [data, setData] = useState(null)
  const [err, setErr] = useState('')
  useEffect(() => {
    api('weather/forecast/').then(setData).catch((e) => setErr(e.message))
    const esc = (e) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', esc)
    return () => window.removeEventListener('keydown', esc)
  }, [onClose])

  const dayName = (iso, index) => {
    if (index === 0) return t('Сегодня')
    if (index === 1) return t('Завтра')
    const d = new Date(`${iso}T12:00:00`)
    const name = lang === 'uz' ? script(UZ_DAYS[d.getDay()]) : new Intl.DateTimeFormat(locale, { weekday: 'long' }).format(d)
    return name[0].toUpperCase() + name.slice(1)
  }
  const shortDate = (iso) => {
    const d = new Date(`${iso}T12:00:00`)
    return lang === 'uz' ? script(`${d.getDate()}-${UZ_MONTHS[d.getMonth()]}`) : new Intl.DateTimeFormat(locale, { day: 'numeric', month: 'short' }).format(d)
  }

  const cur = data?.current
  const today = data?.days?.[0]
  const [kind, label] = weatherKind(cur)
  const lows = (data?.days || []).map((d) => d.min).filter((x) => x != null)
  const highs = (data?.days || []).map((d) => d.max).filter((x) => x != null)
  const lo = Math.min(...lows)
  const span = Math.max(Math.max(...highs) - lo, 1)

  return createPortal(
    <div className="wxm-root modal-backdrop wxm-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="wxm" role="dialog" aria-modal="true" aria-label={t('Погода')}>
        <button type="button" className="wxm-close" onClick={onClose} aria-label={t('Закрыть')}>×</button>
        {!data && !err && <div className="wxm-loading"><WeatherIcon kind="sun" size={64} /><span>{t('Загрузка…')}</span></div>}
        {(err || (data && !cur)) && <div className="wxm-loading"><WeatherIcon kind="cloud" size={64} /><span>{err || t('Сервис погоды сейчас недоступен. Попробуйте позже.')}</span></div>}
        {cur && (
          <>
            <section className={`wxm-now wxm-bg-${kind}`}>
              <Scene kind={kind} />
              <div className="wxm-now-main">
                <div className="wxm-now-left">
                  <div className="wxm-place"><b>{t('Ташкент')}</b><span>{t('Сейчас')} · {cur.time}</span></div>
                  <div className="wxm-temp-row">
                    <span className="wxm-big-icon"><WeatherIcon kind={kind} size={104} /></span>
                    <div>
                      <div className="wxm-temp">{plus(cur.temp)}</div>
                      <div className="wxm-label">{t(label)}</div>
                      <div className="wxm-sub">{t('Ощущается как {t}', { t: plus(cur.feels) })}</div>
                      {today && <div className="wxm-hilo"><span>↑ {plus(today.max)}</span><span>↓ {plus(today.min)}</span></div>}
                    </div>
                  </div>
                </div>
                <div className="wxm-stats">
                  <span><i aria-hidden="true">💧</i><small>{t('Влажность')}</small><b>{cur.humidity}%</b><em className="wxm-meter"><u style={{ width: `${cur.humidity}%` }} /></em></span>
                  <span><i aria-hidden="true">🌬️</i><small>{t('Ветер')}</small>
                    <b><svg className="wxm-arrow" style={{ '--deg': `${cur.wind_dir + 180}deg` }} viewBox="0 0 24 24" width="14" height="14" aria-hidden="true"><path d="M12 3l6 16-6-4-6 4z" fill="currentColor" /></svg>{cur.wind} {t('км/ч')}</b>
                    <em>{t(WINDS[Math.round(cur.wind_dir / 45) % 8])}</em></span>
                  <span><i aria-hidden="true">🧭</i><small>{t('Давление')}</small><b>{Math.round(cur.pressure * 0.750062)}</b><em>{t('мм рт. ст.')}</em></span>
                  {today?.uv != null && <span><i aria-hidden="true">🕶️</i><small>{t('УФ-индекс')}</small><b>{today.uv}</b><em>{t(uvLevel(today.uv))}</em></span>}
                  {today?.sunrise && <span><i aria-hidden="true">🌅</i><small>{t('Восход')}</small><b>{today.sunrise}</b><em>{t('рассвет')}</em></span>}
                  {today?.sunset && <span><i aria-hidden="true">🌇</i><small>{t('Закат')}</small><b>{today.sunset}</b><em>{t('закат солнца')}</em></span>}
                </div>
              </div>
            </section>

            {data.hours.length > 0 && (
              <section className="wxm-hours" aria-label={t('По часам')}>
                <h4>{t('По часам')}</h4>
                <div className="wxm-hours-scroll">
                  <div className="wxm-hours-track" style={{ width: data.hours.length * HOUR_W }}>
                    <TempCurve hours={data.hours} />
                    <div className="wxm-hours-row">
                      {data.hours.map((h, i) => (
                        <div key={h.time + i} className="wxm-hour" style={{ '--i': i }}>
                          <small>{i === 0 ? t('Сейчас') : h.time}</small>
                          <WeatherIcon kind={weatherKind(h)[0]} size={30} />
                          <b>{plus(h.temp)}</b>
                          <em className={h.rain >= 30 ? '' : 'dim'}>💧{h.rain ?? 0}%</em>
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              </section>
            )}

            <section className="wxm-days">
              <h4>{t('Прогноз на 10 дней')}</h4>
              <div className="wxm-days-grid">
                {data.days.map((d, i) => (
                  <div key={d.date} className={`wxm-day ${i === 0 ? 'today' : ''}`} style={{ '--i': i }} title={t(weatherKind({ code: d.code, day: true })[1])}>
                    <span className="wxm-day-name"><b>{dayName(d.date, i)}</b><small>{shortDate(d.date)}</small></span>
                    <WeatherIcon kind={weatherKind({ code: d.code, day: true })[0]} size={30} />
                    <em className={d.rain >= 30 ? '' : 'dim'}>💧{d.rain ?? 0}%</em>
                    <span className="wxm-min">{plus(d.min)}</span>
                    <span className="wxm-range"><i style={{ '--from': `${((d.min - lo) / span) * 100}%`, '--to': `${((d.max - lo) / span) * 100}%` }} /></span>
                    <span className="wxm-max">{plus(d.max)}</span>
                  </div>
                ))}
              </div>
            </section>
            <p className="wxm-source">{t('Данные: Open-Meteo, обновляются раз в 30 минут')}</p>
          </>
        )}
      </div>
    </div>,
    document.body,
  )
}
