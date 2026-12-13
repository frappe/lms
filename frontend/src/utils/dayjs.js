import dayjs from 'dayjs/esm'
import relativeTime from 'dayjs/esm/plugin/relativeTime'
import localizedFormat from 'dayjs/esm/plugin/localizedFormat'
import updateLocale from 'dayjs/esm/plugin/updateLocale'
import isToday from 'dayjs/esm/plugin/isToday'
import isSameOrBefore from 'dayjs/esm/plugin/isSameOrBefore'
import isSameOrAfter from 'dayjs/esm/plugin/isSameOrAfter'
import utc from 'dayjs/esm/plugin/utc'
import timezone from 'dayjs/esm/plugin/timezone'

dayjs.extend(updateLocale)
dayjs.extend(relativeTime)
dayjs.extend(localizedFormat)
dayjs.extend(isToday)
dayjs.extend(isSameOrBefore)
dayjs.extend(isSameOrAfter)
dayjs.extend(utc)
dayjs.extend(timezone)

const locales = import.meta.glob('../../node_modules/dayjs/esm/locale/*.js')
const localePath = (name) => `../../node_modules/dayjs/esm/locale/${name}.js`

/** Month names, relative times and `LT` in the user's language, e.g. `pt-BR`. */
export async function loadDateLocale(
	// The Vite dev server renders <html lang> but not the window boot keys.
	language = window.lang || document.documentElement.lang
) {
	const code = (language || 'en').toLowerCase()
	const name = [code, code.split('-')[0]].find(
		(candidate) => locales[localePath(candidate)]
	)
	if (!name || name === 'en') return
	try {
		await locales[localePath(name)]()
		dayjs.locale(name)
	} catch (error) {
		console.error('Could not load the date locale', error)
	}
}

// Server datetimes are naive and in the site's timezone, not the browser's.
export function serverTime(value) {
	const zone = window.timezone?.system
	return zone && value ? dayjs.tz(value, zone) : dayjs(value)
}

export default dayjs
