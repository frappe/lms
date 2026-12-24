import { afterEach, describe, expect, it } from 'vitest'
import dayjs from '@/utils/dayjs'
import {
	formatDateTime,
	formatTime,
	formatTimeRange,
	setTimeFormat,
	toHHMM,
} from '@/utils/timeFormat'

afterEach(() => {
	setTimeFormat('HH:mm')
})

describe('timeFormat helpers', () => {
	it("follows System Settings' time format, with no AM/PM", () => {
		expect(formatTime('14:30:00')).toBe('14:30')

		setTimeFormat('HH:mm:ss')
		expect(formatTime('14:30:05')).toBe('14:30:05')
	})

	it('accepts single-digit hours, Date, Dayjs and datetime strings', () => {
		expect(formatTime('9:05:00')).toBe('09:05')
		expect(formatTime('2026-10-04 14:30:00')).toBe('14:30')
		expect(formatTime(new Date(2026, 9, 4, 14, 30))).toBe('14:30')
		expect(formatTime(dayjs('2026-10-04 14:30:00'))).toBe('14:30')
		expect(formatTime('')).toBe('')
		expect(formatTime(null)).toBe('')
		expect(formatTime('25:99')).toBe('')
	})

	it('formats date-times, ranges and zero-padded HH:mm bounds', () => {
		expect(formatDateTime('2026-10-04 14:30:00', 'DD MMM YYYY')).toBe(
			'04 Oct 2026, 14:30'
		)
		expect(formatTimeRange('09:00', '14:30')).toBe('09:00 – 14:30')

		expect(toHHMM('9:00:00')).toBe('09:00')
		expect(toHHMM('')).toBe('')
		expect(toHHMM(null)).toBe('')
	})
})
