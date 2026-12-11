import './weather.css'

/** WMO weather code (Open-Meteo) → kind of icon and its name (a Russian key of words.js). */
export function weatherKind(w) {
  if (!w || w.code == null) return ['sun', 'Погода']
  const c = w.code
  if (c === 0) return w.day ? ['sun', 'Ясно'] : ['moon', 'Ясная ночь']
  if (c <= 2) return w.day ? ['partly', 'Переменная облачность'] : ['partly-night', 'Переменная облачность']
  if (c === 3) return ['cloud', 'Облачно']
  if (c <= 48) return ['fog', 'Туман']
  if (c >= 95) return ['storm', 'Гроза']
  if ((c >= 71 && c <= 77) || c === 85 || c === 86) return ['snow', 'Снег']
  return ['rain', 'Дождь']
}

const CLOUD = 'M7 18.5h9.5a3.6 3.6 0 0 0 .4-7.2A5.2 5.2 0 0 0 7 10.4a4.1 4.1 0 0 0 0 8.1Z'

/** Animated weather icon (as in Face attendance): the sun turns, clouds drift, rain and snow fall; still with reduced motion. */
export default function WeatherIcon({ kind = 'sun', size = 22 }) {
  const sun = (cls = '') => (
    <g className={`wx-sun ${cls}`}>
      <circle cx="12" cy="12" r="4.2" className="wx-sun-core" />
      <g className="wx-rays">
        {[0, 45, 90, 135, 180, 225, 270, 315].map((a) => <path key={a} d="M12 2.6v2.3" transform={`rotate(${a} 12 12)`} />)}
      </g>
    </g>
  )
  const moon = (cls = '') => <path className={`wx-moon ${cls}`} d="M15.5 3.5a8.5 8.5 0 1 0 5 14.8A7 7 0 0 1 15.5 3.5Z" />
  return (
    <svg className={`wx wx-${kind}`} viewBox="0 0 24 24" width={size} height={size} aria-hidden="true">
      {kind === 'sun' && sun()}
      {kind === 'moon' && <>{moon()}<circle className="wx-star" cx="5" cy="5" r=".9" /><circle className="wx-star wx-star2" cx="9" cy="2.6" r=".7" /></>}
      {(kind === 'partly' || kind === 'partly-night') && (
        <>
          <g transform="translate(-3.2 -3.4) scale(.82)">{kind === 'partly' ? sun('wx-small') : moon('wx-small')}</g>
          <g transform="translate(1.6 1.2)"><path className="wx-cloud wx-drift" d={CLOUD} /></g>
        </>
      )}
      {kind === 'cloud' && (
        <>
          <g transform="translate(3.4 -3.6) scale(.78)"><path className="wx-cloud wx-cloud-back wx-drift-slow" d={CLOUD} /></g>
          <path className="wx-cloud wx-drift" d={CLOUD} />
        </>
      )}
      {kind === 'fog' && (
        <>
          <path className="wx-cloud" d={CLOUD} transform="translate(0 -4)" />
          <path className="wx-fog wx-fog1" d="M4 17.5h13" /><path className="wx-fog wx-fog2" d="M7 20.5h13" />
        </>
      )}
      {(kind === 'rain' || kind === 'storm' || kind === 'snow') && <path className="wx-cloud" d={CLOUD} transform="translate(0 -4.5)" />}
      {kind === 'rain' && [6.5, 11, 15.5].map((x, i) => <path key={x} className={`wx-drop wx-d${i}`} d={`M${x} 16.5l-1 2.6`} />)}
      {kind === 'snow' && [7, 12, 17].map((x, i) => <circle key={x} className={`wx-flake wx-d${i}`} cx={x} cy="17" r="1.1" />)}
      {kind === 'storm' && <path className="wx-bolt" d="M12.6 13.5 9.6 18.4h2.6l-1.2 4.1 4-5.6h-2.7l1.5-3.4Z" />}
    </svg>
  )
}
