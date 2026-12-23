/**
 * Student view enrolls the author when it opens on Enrolled. Someone enrolled before got the page
 * as a learner on its first load, so it must not load again: a second load opened a lesson with
 * Lumi twice, and Start waited for both.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { installFrappe, message, methodOf } from './helpers/frappe'
import type { MockRequest } from './helpers/frappe'

const server = { enrolledNow: true }
let requests: MockRequest[]
beforeEach(() => {
	;({ requests } = installFrappe(() => message(server.enrolledNow)))
})

vi.mock('frappe-ui', () => ({
	Button: { template: '<button><slot /></button>' },
	Dialog: { template: '<div />' },
	TabButtons: { template: '<div />' },
	toast: { error: vi.fn() },
}))
vi.mock('@/utils/composables', () => ({
	useScreenSize: () => ({ isMobile: { value: false } }),
}))
vi.mock('@/composables/useStickyStackHeight', () => ({
	useStickyStackHeight: () => ({}),
}))

import StudentViewBar from '@/components/StudentViewBar.vue'

const open = async (enrolledNow: boolean, mode = 'enrolled') => {
	server.enrolledNow = enrolledNow
	const wrapper = mount(StudentViewBar, {
		props: { doctype: 'LMS Course', name: 'posh', modelValue: mode },
		global: { mocks: { __: (globalThis as any).__ } },
	})
	await flushPromises()
	return wrapper
}

describe('student view, opened on Enrolled', () => {
	it('loads the page again when it enrolled the author just now', async () => {
		expect((await open(true)).emitted('change')).toHaveLength(1)
		expect(requests.map((r) => [r.method, methodOf(r)])).toEqual([
			['POST', 'lms.lms.student_view.enroll_self'],
		])
	})

	it('leaves the page alone for someone already enrolled', async () => {
		expect((await open(false)).emitted('change')).toBeUndefined()
	})

	// Guards Enroll Now in the course preview: it switches the mode, and the page then opens
	// the first lesson, also for an author who was enrolled on an earlier visit.
	it('tells the page when someone already enrolled switches to Enrolled', async () => {
		const wrapper = await open(false, 'not-enrolled')
		await wrapper.setProps({ modelValue: 'enrolled' })
		await flushPromises()
		expect(wrapper.emitted('change')).toHaveLength(1)
	})

	it('still waits for the name before it enrolls, without counting that as a switch', async () => {
		server.enrolledNow = false
		const wrapper = mount(StudentViewBar, {
			props: { doctype: 'LMS Course', name: '', modelValue: 'enrolled' },
			global: { mocks: { __: (globalThis as any).__ } },
		})
		await wrapper.setProps({ name: 'posh' })
		await flushPromises()
		expect(wrapper.emitted('change')).toBeUndefined()
	})
})
