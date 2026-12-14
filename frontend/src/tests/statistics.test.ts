import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { installFrappe, message, methodOf } from './helpers/frappe'
import type { MockRequest } from './helpers/frappe'
import { FrappeVue } from '@/data'
// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import Statistics from '@/pages/Statistics.vue'

vi.mock('frappe-ui', async (importOriginal) => ({
	...(await importOriginal<typeof import('frappe-ui')>()),
	usePageMeta: vi.fn(),
}))
vi.mock('@/stores/session', () => ({ sessionStore: () => ({ brand: {} }) }))

const sent = (req: MockRequest) => Object.fromEntries(req.params)
const called = (requests: MockRequest[]) =>
	requests.map((req) => `${req.method} ${methodOf(req).split('.').pop()}`)

describe('Statistics', () => {
	it('reads the totals and each chart through GETs', async () => {
		const { frappe, requests } = installFrappe((req) =>
			message(methodOf(req).endsWith('get_totals') ? { courses: 3 } : [])
		)
		mount(Statistics, {
			global: {
				plugins: [[FrappeVue, frappe]],
				stubs: {
					PageHeader: true,
					Tooltip: { template: '<div><slot /></div>' },
					NumberCard: { template: '<div />' },
					LineChart: true,
					DonutChart: true,
					ChartCard: { template: '<div><slot /></div>' },
				},
			},
		})
		await flushPromises()
		expect(requests.every((req) => req.method === 'GET')).toBe(true)
		expect(
			requests
				.map((req) => sent(req).chart_name)
				.filter(Boolean)
				.sort()
		).toEqual(['Certification', 'Course Enrollments', 'New Signups'])
		expect(
			called(requests)
				.filter((call) => !call.endsWith('get_chart_data'))
				.sort()
		).toEqual(['GET get_course_completion_data', 'GET get_totals'])
	})
})
