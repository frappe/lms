import { ref } from 'vue'
import type { Dayjs } from 'dayjs'
import dayjs from '@/utils/dayjs'

export type TimeInput = string | number | Date | Dayjs | null | undefined

// System Settings' Time Format, with Frappe's own fallback (datetime.js).
const currentTimeFormat = ref<string>(
	(typeof window !== 'undefined' &&
		(window as { time_format?: string }).time_format) ||
		'HH:mm:ss'
)

export const getTimeFormat = (): string => currentTimeFormat.value

export const setTimeFormat = (value: string): void => {
	currentTimeFormat.value = value
	;(window as { time_format?: string }).time_format = value
}

const TIME_ONLY_RE = /^(\d{1,2}):(\d{1,2})(?::(\d{1,2}))?$/

const validDayjs = (parsed: Dayjs): Dayjs | null =>
	typeof parsed?.isValid === 'function'
		? parsed.isValid()
			? parsed
			: null
		: parsed

const toDayjs = (value: TimeInput): Dayjs | null => {
	if (value === null || value === undefined || value === '') return null
	if (
		typeof value === 'object' &&
		typeof (value as Dayjs).format === 'function'
	) {
		return validDayjs(value as Dayjs)
	}
	if (typeof value === 'string') {
		const trimmed = value.trim()
		if (!trimmed) return null
		const match = TIME_ONLY_RE.exec(trimmed)
		if (match) {
			const hour = Number(match[1])
			const minute = Number(match[2])
			const second = match[3] ? Number(match[3]) : 0
			if (hour > 23 || minute > 59 || second > 59) return null
			return validDayjs(dayjs(new Date(2000, 0, 1, hour, minute, second)))
		}
		return validDayjs(dayjs(trimmed))
	}
	return validDayjs(dayjs(value))
}

export const formatTime = (value: TimeInput): string => {
	const parsed = toDayjs(value)
	if (!parsed) return ''
	return parsed.format(getTimeFormat())
}

export const formatDateTime = (
	value: TimeInput,
	datePattern = 'DD MMM YYYY'
): string => {
	const parsed = toDayjs(value)
	if (!parsed) return ''
	return parsed.format(`${datePattern}, ${getTimeFormat()}`)
}

export const formatTimeRange = (start: TimeInput, end: TimeInput): string =>
	`${formatTime(start)} – ${formatTime(end)}`

// Zero-pad Frappe `Time` strings ("9:00:00" -> "09:00") for TimePicker bounds.
export const toHHMM = (value: string | null | undefined): string => {
	if (!value) return ''
	const [hour = '', minute = ''] = value.split(':')
	if (!minute) return ''
	return `${hour.padStart(2, '0')}:${minute.padStart(2, '0')}`
}
