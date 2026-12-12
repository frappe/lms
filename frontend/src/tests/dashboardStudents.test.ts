import { beforeEach, describe, expect, it, vi } from 'vitest'
import { effectScope, ref } from 'vue'
import { flushPromises } from '@vue/test-utils'

const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }))
vi.mock('frappe-ui', async (original) => ({
	...(await original<typeof import('frappe-ui')>()),
	toast,
}))
vi.mock('@/utils/bulkDelete', () => ({ useBulkDeleteDocs: () => vi.fn() }))

import { useDashboardStudents } from '@/composables/dashboard/useDashboardStudents'
import { useStudentReminder } from '@/composables/dashboard/useDashboard'
import { installFrappe, message, methodOf } from './helpers/frappe'
import type { FrappeConfig } from '@/data'
import type { MockRequest, MockResponse } from './helpers/frappe'

const STUDENTS = 'lms.lms.dashboard.course.get_course_students'
let requests: MockRequest[]
let frappe: FrappeConfig
let answer: (req: MockRequest) => MockResponse

const page = (...rows: string[]) =>
	message({
		total: rows.length,
		rows: rows.map((enrollment) => ({ enrollment })),
	})

// Each test asks for its own course: swrv dedupes a key fetched moments ago.
const open = (course: string) =>
	effectScope().run(() =>
		useDashboardStudents({
			url: STUDENTS,
			doctype: 'LMS Enrollment',
			stage: ref(null),
			filterGroups: [],
			filterLabels: {},
			params: (paging) => ({ course, ...paging }),
			onRemoved: () => {},
		})
	)!

beforeEach(() => {
	vi.clearAllMocks()
	answer = () => page('E1')
	;({ requests, frappe } = installFrappe((req) => answer(req)))
})

describe('dashboard students', () => {
	it('reads the first page through GET, unset search left out', async () => {
		const list = open('c1')
		await flushPromises()
		expect(requests.map((r) => [r.method, methodOf(r)])).toEqual([
			['GET', STUDENTS],
		])
		expect(requests[0].params.toString()).toBe(
			'course=c1&start=0&page_length=20'
		)
		expect(list.rows.value).toEqual([{ enrollment: 'E1' }])
	})

	it('loads the same page again on reload and on a revalidation by method', async () => {
		const list = open('c2')
		await flushPromises()
		answer = () => page('E1', 'E2')
		list.reload()
		await flushPromises()
		expect(list.total.value).toBe(2)
		answer = () => page('E3')
		await frappe.mutate((key) => key.startsWith(`${STUDENTS}?`))
		await flushPromises()
		expect(list.rows.value).toEqual([{ enrollment: 'E3' }])
		expect(requests).toHaveLength(3)
	})

	it('keeps the page and toasts when its refresh fails, and says so for new params', async () => {
		const list = open('c3')
		await flushPromises()
		answer = () => ({ status: 500, data: {} })
		list.reload()
		await flushPromises()
		expect(list.rows.value).toEqual([{ enrollment: 'E1' }])
		expect(toast.error).toHaveBeenCalledTimes(1)
		list.showPage(20)
		await flushPromises()
		expect(list.rows.value).toEqual([])
		expect(list.error.value).toBeTruthy()
	})
})

describe('student reminder', () => {
	it('posts and names who got it', async () => {
		answer = () => message({ sent_to: 'Ann' })
		const { sendReminder, reminder } = effectScope().run(() =>
			useStudentReminder(
				'lms.lms.dashboard.course_student.send_course_reminder'
			)
		)!
		sendReminder({ course: 'c', enrollment: 'E1' })
		expect(reminder.loading).toBe(true)
		await flushPromises()
		expect(requests.map((r) => r.method)).toEqual(['POST'])
		expect(toast.success).toHaveBeenCalledWith('Reminder sent to Ann')
		expect(reminder.loading).toBe(false)
	})
})
