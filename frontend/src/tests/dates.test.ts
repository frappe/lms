import { afterEach, describe, expect, it, vi } from 'vitest'

process.env.TZ = 'Asia/Kolkata'

import dayjs, { serverTime } from '@/utils/dayjs'
import { timeAgo } from '@/utils/format'
import { formatTimezone, nextOccurrence } from '@/utils/timezone'
import {
	dayTotal,
	newRange,
	nextRange,
	rangeErrors,
	toRows,
	toTimeOff,
	toWeek,
} from '@/utils/evaluatorAvailability'

afterEach(() => vi.useRealTimers())

describe('formatTimezone', () => {
	it.each([
		['Asia/Kolkata', '2026-07-29', 'Asia/Kolkata (GMT+5:30)'],
		['UTC', '2026-07-29', 'UTC (GMT+0:00)'],
		// The offset is the one on that date, not today.
		['America/New_York', '2026-01-15', 'America/New_York (GMT-5:00)'],
		['America/New_York', '2026-07-29 06:30:00', 'America/New_York (GMT-4:00)'],
		// A date-only value is read on that date: Santiago moves to GMT-3 overnight on 2026-09-05.
		['America/Santiago', '2026-09-06', 'America/Santiago (GMT-3:00)'],
		['America/Santiago', '2026-09-05', 'America/Santiago (GMT-4:00)'],
		['IST (GMT+5:30)', '2026-07-29', 'IST (GMT+5:30)'],
		['../../etc/passwd', '2026-07-29', '../../etc/passwd'],
		[null, undefined, ''],
	])('labels %s on %s as %s', (zone, date, label) => {
		expect(formatTimezone(zone, date)).toBe(label)
	})
})

describe('nextOccurrence', () => {
	it.each([
		['2026-07-01', '2026-08-01', '2026-09-01', '2026-08-01'],
		['2026-08-15', '2026-08-01', '2026-09-01', '2026-08-15'],
		['2026-10-01', '2026-08-01', '2026-09-01', '2026-09-01'],
		['2026-08-15', '2026-08-01', null, '2026-08-15'],
		['2026-08-15', null, '2026-09-01', undefined],
	])('on %s for a batch %s to %s is %s', (today, start, end, next) => {
		vi.useFakeTimers()
		vi.setSystemTime(new Date(`${today}T09:00:00`))
		expect(nextOccurrence(start, end)).toBe(next)
	})
})

describe('naive server datetimes', () => {
	// 12:00 in Riyadh (UTC+3) is 14:30 in Kolkata (UTC+5:30).
	const freeze = () => {
		vi.useFakeTimers()
		vi.setSystemTime(new Date('2026-10-16T09:00:00Z'))
	}
	afterEach(() => delete (window as any).timezone)

	it('reads them in the site timezone, not the browser one', () => {
		freeze()
		;(window as any).timezone = { system: 'Asia/Riyadh' }
		expect(timeAgo('2026-10-16 11:58:50.123456')).toBe('a minute ago')
		expect(serverTime('2026-10-16 11:58:50').fromNow()).toBe('a minute ago')
	})

	it('reads them browser-local when boot has no timezone', () => {
		freeze()
		expect(serverTime('2026-10-16 14:29:00').valueOf()).toBe(
			dayjs('2026-10-16 14:29:00').valueOf()
		)
	})
})

describe('evaluator availability', () => {
	it('groups rows by weekday, sorted, and flattens back in week order', () => {
		const week = toWeek([
			{ day: 'Wednesday', start_time: '10:00:00', end_time: '11:00:00' },
			{ day: 'Monday', start_time: '14:00:00', end_time: '15:00:00' },
			{ day: 'Monday', start_time: '9:00:00', end_time: '10:00:00' },
		])
		expect(toRows(week)).toEqual([
			{ day: 'Monday', start_time: '09:00', end_time: '10:00' },
			{ day: 'Monday', start_time: '14:00', end_time: '15:00' },
			{ day: 'Wednesday', start_time: '10:00', end_time: '11:00' },
		])
	})

	it.each([
		[[], '09:00', '10:00'],
		[[['09:00', '12:00']], '12:00', '13:00'],
		[[['20:00', '23:30']], '23:30', '23:59'],
	])('after %o adds a range from %s to %s', (ranges, start, end) => {
		const built = ranges.map(([from, to]) => newRange(from, to))
		expect(nextRange(built)).toMatchObject({ start, end })
	})

	it.each([
		[[['11:00', '10:00']], ['End time must be after the start time.']],
		[[['09:00', '']], ['Set both a start and an end time.']],
		[
			[
				['09:00', '12:00'],
				['11:00', '13:00'],
			],
			['Overlaps with 11:00 – 13:00.', 'Overlaps with 09:00 – 12:00.'],
		],
		[
			[
				['09:00', '12:00'],
				['12:00', '13:00'],
			],
			[undefined, undefined],
		],
	])('finds in %o the errors %o', (ranges, errors) => {
		const built = ranges.map(([start, end]) => newRange(start, end))
		const found = rangeErrors(built)
		expect(built.map((range) => found[range.key])).toEqual(errors)
	})

	it('totals a day, skipping invalid ranges', () => {
		const ranges = [
			['09:00', '10:00'],
			['14:00', '15:30'],
			['10:00', '09:00'],
			['', '12:00'],
		].map(([start, end]) => newRange(start, end))
		expect(dayTotal(ranges)).toBe('2h 30m')
	})

	it('reads time off only as a complete pair', () => {
		expect(
			toTimeOff({
				unavailable_from: '2030-05-01',
				unavailable_to: '2030-05-03',
			})
		).toEqual(['2030-05-01', '2030-05-03'])
		expect(
			toTimeOff({ unavailable_from: '2030-05-01', unavailable_to: null })
		).toEqual([])
	})
})
