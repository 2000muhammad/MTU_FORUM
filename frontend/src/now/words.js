import { inScript, isUzbek, useI18n } from './siteI18n.jsx'

/**
 * Words of the weather and holidays windows (taken over from Face attendance): the key is the Russian text,
 * Uzbek in Cyrillic is made from the Latin one, as everywhere on the site.
 */
const WORDS = {
  // weather
  'Погода': { uz: 'Ob-havo', en: 'Weather' },
  'Ясно': { uz: 'Ochiq havo', en: 'Clear' },
  'Ясная ночь': { uz: 'Ochiq tun', en: 'Clear night' },
  'Переменная облачность': { uz: 'Qisman bulutli', en: 'Partly cloudy' },
  'Облачно': { uz: 'Bulutli', en: 'Cloudy' },
  'Туман': { uz: 'Tuman', en: 'Fog' },
  'Гроза': { uz: 'Momaqaldiroq', en: 'Thunderstorm' },
  'Снег': { uz: 'Qor', en: 'Snow' },
  'Дождь': { uz: 'Yomgʻir', en: 'Rain' },
  'Ташкент': { uz: 'Toshkent', en: 'Tashkent' },
  'Сейчас': { uz: 'Hozir', en: 'Now' },
  'Ощущается как {t}': { uz: '{t} kabi seziladi', en: 'Feels like {t}' },
  'Влажность': { uz: 'Namlik', en: 'Humidity' },
  'Ветер': { uz: 'Shamol', en: 'Wind' },
  'км/ч': { uz: 'km/soat', en: 'km/h' },
  'Давление': { uz: 'Bosim', en: 'Pressure' },
  'мм рт. ст.': { uz: 'mm sim. ust.', en: 'mmHg' },
  'УФ-индекс': { uz: 'UB-indeks', en: 'UV index' },
  'низкий': { uz: 'past', en: 'low' },
  'умеренный': { uz: 'oʻrtacha', en: 'moderate' },
  'высокий': { uz: 'yuqori', en: 'high' },
  'очень высокий': { uz: 'juda yuqori', en: 'very high' },
  'экстремальный': { uz: 'ekstremal', en: 'extreme' },
  'Восход': { uz: 'Quyosh chiqishi', en: 'Sunrise' },
  'рассвет': { uz: 'tong', en: 'dawn' },
  'Закат': { uz: 'Quyosh botishi', en: 'Sunset' },
  'закат солнца': { uz: 'kechqurun', en: 'dusk' },
  'По часам': { uz: 'Soatlar boʻyicha', en: 'Hourly' },
  'Прогноз на 10 дней': { uz: '10 kunlik prognoz', en: '10-day forecast' },
  'Загрузка…': { uz: 'Yuklanmoqda…', en: 'Loading…' },
  'Сервис погоды сейчас недоступен. Попробуйте позже.': { uz: 'Ob-havo xizmati hozir ishlamayapti. Keyinroq urinib koʻring.', en: 'The weather service is unavailable now. Try again later.' },
  'Данные: Open-Meteo, обновляются раз в 30 минут': { uz: 'Maʼlumot: Open-Meteo, har 30 daqiqada yangilanadi', en: 'Data: Open-Meteo, refreshed every 30 minutes' },
  'Закрыть': { uz: 'Yopish', en: 'Close' },
  'Погода на 10 дней': { uz: '10 kunlik ob-havo', en: '10-day weather' },
  'С': { uz: 'shimol', en: 'N' }, 'СВ': { uz: 'shimoli-sharq', en: 'NE' }, 'В': { uz: 'sharq', en: 'E' }, 'ЮВ': { uz: 'janubi-sharq', en: 'SE' },
  'Ю': { uz: 'janub', en: 'S' }, 'ЮЗ': { uz: 'janubi-gʻarb', en: 'SW' }, 'З': { uz: 'gʻarb', en: 'W' }, 'СЗ': { uz: 'shimoli-gʻarb', en: 'NW' },
  // holidays
  'дн.': { uz: 'kun', en: 'days' },
  'Назад': { uz: 'Orqaga', en: 'Back' },
  'Вперёд': { uz: 'Oldinga', en: 'Forward' },
  'До ближайшего выходного': { uz: 'Eng yaqin dam olish kunigacha', en: 'Until the next day off' },
  'До праздника': { uz: 'Bayramgacha', en: 'Until the holiday' },
  'Предыдущий месяц': { uz: 'Oldingi oy', en: 'Previous month' },
  'Следующий месяц': { uz: 'Keyingi oy', en: 'Next month' },
  'Выходной — не работаем': { uz: 'Dam olish kuni — ishlamaymiz', en: 'Day off — not working' },
  'Рабочий день — праздник отмечается, но работаем': { uz: 'Ish kuni — bayram nishonlanadi, lekin ishlaymiz', en: 'Working day — the date is marked, but we work' },
  'Выходной день (суббота или воскресенье)': { uz: 'Dam olish kuni (shanba yoki yakshanba)', en: 'Weekend (Saturday or Sunday)' },
  'Обычный рабочий день': { uz: 'Oddiy ish kuni', en: 'Regular working day' },
  'дата уточняется': { uz: 'sana aniqlanmoqda', en: 'date to be confirmed' },
  'Выходной': { uz: 'Dam olish kuni', en: 'Day off' },
  'Рабочий день': { uz: 'Ish kuni', en: 'Working day' },
  'Сегодня': { uz: 'Bugun', en: 'Today' },
  'Завтра': { uz: 'Ertaga', en: 'Tomorrow' },
  'через {n} дн.': { uz: '{n} kundan keyin', en: 'in {n} days' },
  'Праздники': { uz: 'Bayramlar', en: 'Holidays' },
  'Праздники и календарь': { uz: 'Bayramlar va kalendar', en: 'Holidays and calendar' },
  'Фото': { uz: 'Foto', en: 'Photo' },
  'Сегодня праздник': { uz: 'Bugun bayram', en: 'Today is a holiday' },
  'Календарь': { uz: 'Kalendar', en: 'Calendar' },
  'Даты хайитов — ориентировочные, точную дату объявляет указ.': { uz: 'Hayit sanalari taxminiy, aniq sanani farmon eʼlon qiladi.', en: 'Eid dates are approximate; the exact date is set by decree.' },
}

/** Site language → ru, uz or en (Cyrillic Uzbek reads the Latin words and converts them). */
export const baseLang = (language) => (isUzbek(language) ? 'uz' : ['ru', 'en'].includes(language) ? language : 'ru')
export const LOCALES = { ru: 'ru-RU', uz: 'uz-Latn-UZ', uzn: 'uz-Latn-UZ', uzc: 'uz-Cyrl-UZ', en: 'en-GB' }

export function useWords() {
  const { language } = useI18n()
  const lang = baseLang(language)
  const script = (text) => inScript(language, text)
  const t = (key, vars) => {
    const text = lang === 'ru' ? key : WORDS[key]?.[lang] ?? key
    const filled = vars ? text.replace(/\{(\w+)\}/g, (m, k) => (k in vars ? String(vars[k]) : m)) : text
    return script(filled)
  }
  return { t, lang, language, script, locale: LOCALES[language] ?? 'ru-RU' }
}
