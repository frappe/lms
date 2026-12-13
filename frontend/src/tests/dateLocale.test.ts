import { afterEach, describe, expect, it } from 'vitest'
import dayjs, { loadDateLocale } from '@/utils/dayjs'
// @ts-expect-error index.js has no type declarations
import { formatTime, getFormattedDateRange } from '@/utils'

afterEach(() => {
	dayjs.locale('en')
})

// #2578: batch cards and side panels showed `27 Jul 2026` and `7:30 PM` in every
// language, as dayjs only had the RTL locales and times used a fixed 12h pattern.
describe('batch dates and times', () => {
	it('stay as they were in English', async () => {
		await loadDateLocale('en')
		expect(getFormattedDateRange('2026-07-27', '2026-07-27')).toBe(
			'27 Jul 2026'
		)
		expect(formatTime('19:30:00')).toBe('7:30 PM')
	})

	it('follow a regional language such as pt-BR', async () => {
		await loadDateLocale('pt-BR')
		expect(getFormattedDateRange('2026-07-27', '2026-07-27')).toBe(
			'27 jul 2026'
		)
		expect(formatTime('19:30:00')).toBe('19:30')
	})

	it('fall back to the base language dayjs has', async () => {
		await loadDateLocale('de-CH-x')
		expect(formatTime('19:30:00')).toBe('19:30')
	})
})
