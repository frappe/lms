import { afterEach, describe, expect, it } from 'vitest'
import dayjs from '@/utils/dayjs'
import {
	formatDateTime,
	formatTime,
	formatTimeRange,
	getCalendarTimeFormat,
	getTimeDisplayFormat,
	getTimeFormat,
	is24Hour,
	setTimeFormat,
	toHHMM,
} from '@/utils/timeFormat'

afterEach(() => {
	setTimeFormat('12-hour')
	dayjs.locale('en')
})

describe('timeFormat setting and helpers', () => {
	it('defaults to 12-hour and falls back on invalid values', () => {
		expect(getTimeFormat()).toBe('12-hour')
		expect(is24Hour()).toBe(false)
		expect(getTimeDisplayFormat()).toBe('h:mm A')
		expect(getCalendarTimeFormat()).toBe('12h')

		setTimeFormat('invalid')
		expect(getTimeFormat()).toBe('12-hour')
	})

	it('switches between 12-hour and 24-hour reactively', () => {
		setTimeFormat('24-hour')
		expect(getTimeFormat()).toBe('24-hour')
		expect(is24Hour()).toBe(true)
		expect(getTimeDisplayFormat()).toBe('HH:mm')
		expect(getCalendarTimeFormat()).toBe('24h')
		expect(formatTime('09:05:00')).toBe('09:05')
		expect(formatTime('14:30:00')).toBe('14:30')
		expect(formatTime('00:00')).toBe('00:00')

		setTimeFormat('12-hour')
		expect(formatTime('09:05:00')).toBe('9:05 AM')
		expect(formatTime('14:30:00')).toBe('2:30 PM')
		expect(formatTime('00:00')).toBe('12:00 AM')
		expect(formatTime('12:00')).toBe('12:00 PM')
	})

	it('accepts single-digit hours, Date, Dayjs, and datetime strings', () => {
		expect(formatTime('9:05:00')).toBe('9:05 AM')
		expect(formatTime('2026-10-04 14:30:00')).toBe('2:30 PM')
		expect(formatTime(new Date(2026, 9, 4, 14, 30))).toBe('2:30 PM')
		expect(formatTime(dayjs('2026-10-04 14:30:00'))).toBe('2:30 PM')
		expect(formatTime('')).toBe('')
		expect(formatTime(null)).toBe('')
		expect(formatTime('25:99')).toBe('')
	})

	it('formats Arabic 12-hour times with ص/م including 12:00 PM noon', () => {
		dayjs.locale('ar')
		expect(formatTime('00:00')).toBe('12:00 ص')
		expect(formatTime('09:30')).toBe('9:30 ص')
		expect(formatTime('12:00')).toBe('12:00 م')
		expect(formatTime('12:30')).toBe('12:30 م')
		expect(formatTime('14:30')).toBe('2:30 م')

		setTimeFormat('24-hour')
		expect(formatTime('12:00')).toBe('12:00')
		expect(formatTime('14:30')).toBe('14:30')
	})

	it('formats date-times, ranges, and zero-padded HH:mm bounds', () => {
		expect(formatDateTime('2026-10-04 14:30:00', 'DD MMM YYYY')).toBe(
			'04 Oct 2026, 2:30 PM'
		)
		expect(formatTimeRange('09:00', '14:30')).toBe('9:00 AM – 2:30 PM')

		setTimeFormat('24-hour')
		expect(formatDateTime('2026-10-04 14:30:00', 'DD MMM YYYY')).toBe(
			'04 Oct 2026, 14:30'
		)
		expect(formatTimeRange('09:00', '14:30')).toBe('09:00 – 14:30')

		expect(toHHMM('9:00:00')).toBe('09:00')
		expect(toHHMM('14:30:00')).toBe('14:30')
		expect(toHHMM('')).toBe('')
		expect(toHHMM(null)).toBe('')
	})
})
