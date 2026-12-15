import dayjs from 'dayjs/esm'
import relativeTime from 'dayjs/esm/plugin/relativeTime'
import localizedFormat from 'dayjs/esm/plugin/localizedFormat'
import updateLocale from 'dayjs/esm/plugin/updateLocale'
import isToday from 'dayjs/esm/plugin/isToday'
import isSameOrBefore from 'dayjs/esm/plugin/isSameOrBefore'
import isSameOrAfter from 'dayjs/esm/plugin/isSameOrAfter'
import utc from 'dayjs/esm/plugin/utc'
import timezone from 'dayjs/esm/plugin/timezone'
import 'dayjs/esm/locale/ar'
import 'dayjs/esm/locale/he'
import 'dayjs/esm/locale/fa'
import 'dayjs/esm/locale/ur'

dayjs.extend(updateLocale)
dayjs.extend(relativeTime)
dayjs.extend(localizedFormat)
dayjs.extend(isToday)
dayjs.extend(isSameOrBefore)
dayjs.extend(isSameOrAfter)
dayjs.extend(utc)
dayjs.extend(timezone)

// Fix upstream dayjs `ar` bug (`hour > 12` marks 12:00 PM as ص/AM instead of م/PM).
dayjs.updateLocale('ar', {
	meridiem: (hour) => (hour >= 12 ? 'م' : 'ص'),
})

// The Vite dev server renders <html lang> but not the window boot keys.
const lang = (window.lang || document.documentElement.lang || '')
	.toLowerCase()
	.split('-')[0]

if (
	document.documentElement.dir === 'rtl' &&
	['ar', 'he', 'fa', 'ur'].includes(lang)
) {
	dayjs.locale(lang)
}

// Server datetimes are naive and in the site's timezone, not the browser's.
export function serverTime(value) {
	const zone = window.timezone?.system
	return zone && value ? dayjs.tz(value, zone) : dayjs(value)
}

export default dayjs
