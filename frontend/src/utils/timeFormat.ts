import { ref } from 'vue'
import type { Dayjs } from 'dayjs'
import dayjs from '@/utils/dayjs'

export type TimeFormatSetting = '12-hour' | '24-hour'
export type CalendarTimeFormat = '12h' | '24h'
export type TimeInput = string | number | Date | Dayjs | null | undefined

export const TIME_FORMAT_DEFAULT: TimeFormatSetting = '12-hour'

const normalizeSetting = (value: unknown): TimeFormatSetting =>
	value === '24-hour' ? '24-hour' : TIME_FORMAT_DEFAULT

const readBootTimeFormat = (): TimeFormatSetting =>
	typeof window !== 'undefined'
		? normalizeSetting((window as { time_format?: unknown }).time_format)
		: TIME_FORMAT_DEFAULT

const currentTimeFormat = ref<TimeFormatSetting>(readBootTimeFormat())

export const getTimeFormat = (): TimeFormatSetting => currentTimeFormat.value

export const setTimeFormat = (value: unknown): TimeFormatSetting => {
	const resolved = normalizeSetting(value)
	currentTimeFormat.value = resolved
	if (typeof window !== 'undefined') {
		;(window as { time_format?: TimeFormatSetting }).time_format = resolved
	}
	return resolved
}

export const is24Hour = (): boolean => currentTimeFormat.value === '24-hour'

export const getTimeDisplayFormat = (): 'HH:mm' | 'h:mm A' =>
	is24Hour() ? 'HH:mm' : 'h:mm A'

export const getCalendarTimeFormat = (): CalendarTimeFormat =>
	is24Hour() ? '24h' : '12h'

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
	return parsed.format(getTimeDisplayFormat())
}

export const formatDateTime = (
	value: TimeInput,
	datePattern = 'DD MMM YYYY'
): string => {
	const parsed = toDayjs(value)
	if (!parsed) return ''
	return parsed.format(`${datePattern}, ${getTimeDisplayFormat()}`)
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
