/**
 * Holidays of Uzbekistan for the holidays window (as in Face attendance). Fixed dates come from the Labour Code;
 * the Eids follow the lunar calendar, so their dates are approximate and marked `tentative` (a decree sets the day).
 */
const FIXED = [
  [1, 1, { uz: 'Yangi yil', ru: 'Новый год', en: 'New Year' }, '🎄', true],
  [1, 14, { uz: 'Vatan himoyachilari kuni', ru: 'День защитников Родины', en: 'Defenders of the Motherland Day' }, '🛡️', false],
  [3, 8, { uz: 'Xalqaro xotin-qizlar kuni', ru: 'Международный женский день', en: "International Women's Day" }, '🌷', true],
  [3, 21, { uz: 'Navroʻz bayrami', ru: 'Навруз', en: 'Nowruz' }, '🌸', true],
  [5, 9, { uz: 'Xotira va qadrlash kuni', ru: 'День памяти и почестей', en: 'Day of Remembrance and Honour' }, '🕊️', true],
  [9, 1, { uz: 'Mustaqillik kuni', ru: 'День независимости', en: 'Independence Day' }, '🎆', true],
  [10, 1, { uz: 'Oʻqituvchi va murabbiylar kuni', ru: 'День учителей и наставников', en: "Teachers' and Mentors' Day" }, '📚', true],
  [12, 8, { uz: 'Konstitutsiya kuni', ru: 'День Конституции', en: 'Constitution Day' }, '📜', true],
]
const EID_FITR = { uz: 'Ramazon hayiti', ru: 'Рамазан хайит', en: 'Eid al-Fitr' }
const EID_ADHA = { uz: 'Qurbon hayiti', ru: 'Курбан хайит', en: 'Eid al-Adha' }
// approximate Eid dates by year: [Ramadan, Qurban]
const LUNAR = {
  2026: ['2026-03-20', '2026-05-27'],
  2027: ['2027-03-10', '2027-05-16'],
  2028: ['2028-02-27', '2028-05-05'],
}

const DAY = 86400000
export const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
export const at = (s) => new Date(`${s}T12:00:00`)
const daysBetween = (from, to) => Math.round((at(iso(to)).getTime() - at(iso(from)).getTime()) / DAY)

/** Holidays from today for a year ahead, by date. `lang` is ru, uz or en. */
export function upcomingHolidays(today, lang) {
  const out = []
  for (const year of [today.getFullYear(), today.getFullYear() + 1]) {
    for (const [m, d, title, icon, rest] of FIXED) {
      const day = new Date(year, m - 1, d)
      out.push({ date: iso(day), daysLeft: daysBetween(today, day), title: title[lang], icon, rest, tentative: false })
    }
    const lunar = LUNAR[year]
    if (lunar) {
      out.push({ date: lunar[0], daysLeft: daysBetween(today, at(lunar[0])), title: EID_FITR[lang], icon: '🕌', rest: true, tentative: true })
      out.push({ date: lunar[1], daysLeft: daysBetween(today, at(lunar[1])), title: EID_ADHA[lang], icon: '🐑', rest: true, tentative: true })
    }
  }
  return out.filter((h) => h.daysLeft >= 0 && h.daysLeft <= 366).sort((a, b) => a.date.localeCompare(b.date))
}
