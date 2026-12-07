import { describe, expect, it, vi } from 'vitest'
import { defineComponent, h, nextTick, reactive } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'

const { submitResource } = vi.hoisted(() => ({ submitResource: vi.fn() }))

vi.mock('frappe-ui', () => ({
	createDocumentResource: () =>
		reactive({
			doc: {
				name: 'cohort-1',
				title: 'Cohort 1',
				description: 'For new devs',
				batch_details: '<p>Weekly</p>',
				start_date: '2026-12-01',
				end_date: '2026-12-20',
				start_time: '10:00',
				end_time: '11:00',
				timezone: 'Asia/Kolkata',
				// What a Moderator's read returns: user IDs, emails on older sites.
				instructors: [{ instructor: 'ada@example.com' }],
			},
			reload: vi.fn(),
			setValue: { loading: false },
		}),
	toast: { success: vi.fn() },
}))
vi.mock('@/utils', () => ({
	getMetaInfo: () => Promise.resolve(),
	updateMetaInfo: vi.fn(),
}))
vi.mock('@/utils/resource', () => ({
	submitResource,
	reportAutosaveError: vi.fn(),
}))
vi.stubGlobal('__', (text: string) => text)

import { useBatchForm } from '@/pages/Batches/composables/useBatchForm'

function withSetup<T>(setup: () => T): T {
	let result!: T
	mount(
		defineComponent({
			setup() {
				result = setup()
				return () => h('div')
			},
		})
	)
	return result
}

describe('the batch form names instructors by username', () => {
	it('loads them from the batch details and saves them as usernames', async () => {
		const batch = reactive({
			data: { instructors: [{ username: 'ada', full_name: 'Ada' }] },
			reload: vi.fn(),
		})
		const form = withSetup(() =>
			useBatchForm(
				() => 'cohort-1',
				batch as never,
				() => true
			)
		)
		await flushPromises()
		expect(form.instructors.value).toEqual(['ada'])
		expect(form.isDirty.value).toBe(false)

		form.instructors.value = ['ada', 'cora']
		await nextTick()
		expect(form.isDirty.value).toBe(true)
		await form.submit()

		const payload = submitResource.mock.calls[0][1]
		expect(payload.instructor_usernames).toEqual(['ada', 'cora'])
		expect(payload).not.toHaveProperty('instructors')
	})
})
