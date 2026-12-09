/**
 * Student view enrolls the author when it opens on Enrolled. Someone enrolled before got the page
 * as a learner on its first load, so it must not load again: a second load opened a lesson with
 * Lumi twice, and Start waited for both.
 */
import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'

const server = vi.hoisted(() => ({ enrolledNow: true as boolean | null }))

vi.mock('frappe-ui', () => ({
	Button: { template: '<button><slot /></button>' },
	Dialog: { template: '<div />' },
	TabButtons: { template: '<div />' },
	toast: { error: vi.fn() },
	createResource: () => ({
		submit: (_params: unknown, handlers: { onSuccess?: (data: unknown) => void }) => {
			handlers?.onSuccess?.(server.enrolledNow)
			return Promise.resolve(server.enrolledNow)
		},
	}),
}))
vi.mock('@/utils/composables', () => ({ useScreenSize: () => ({ isMobile: { value: false } }) }))
vi.mock('@/composables/useStickyStackHeight', () => ({ useStickyStackHeight: () => ({}) }))

import StudentViewBar from '@/components/StudentViewBar.vue'

const open = async (enrolledNow: boolean | null) => {
	server.enrolledNow = enrolledNow
	const wrapper = mount(StudentViewBar, {
		props: { doctype: 'LMS Course', name: 'posh', modelValue: 'enrolled' },
		global: { mocks: { __: (globalThis as any).__ } },
	})
	await flushPromises()
	return wrapper
}

describe('student view, opened on Enrolled', () => {
	it('loads the page again when it enrolled the author just now', async () => {
		expect((await open(true)).emitted('change')).toHaveLength(1)
	})

	it('leaves the page alone for someone already enrolled', async () => {
		expect((await open(false)).emitted('change')).toBeUndefined()
	})

	it('loads the page again when an older server does not say', async () => {
		expect((await open(null)).emitted('change')).toHaveLength(1)
	})
})
