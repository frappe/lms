import { describe, expect, it, vi } from 'vitest'
import { defineComponent, h, nextTick, reactive } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'

const { submitResource } = vi.hoisted(() => ({ submitResource: vi.fn() }))

vi.mock('frappe-ui', () => ({
	createDocumentResource: () => {
		const serverDoc = () => ({
			name: 'cohort-1',
			title: 'Cohort 1',
			category: 'Engineering',
			description: 'For new devs',
			batch_details: '<p>Weekly</p>',
			start_date: '2026-12-01',
			end_date: '2026-12-20',
			start_time: '10:00',
			end_time: '11:00',
			timezone: 'Asia/Kolkata',
			// The legacy rows People derives; only Moderators may write them.
			instructors: [{ instructor: 'ada@example.com' }],
			people: [{ member: 'ada@example.com', role: 'Editor' }],
		})
		return reactive({
			doc: serverDoc(),
			// As the server sent it: the form loads until it has this, then saves what changed.
			originalDoc: serverDoc(),
			reload: vi.fn(),
			setValue: { loading: false },
		})
	},
	toast: { success: vi.fn(), warning: vi.fn() },
}))
vi.mock('@/utils', () => ({
	getMetaInfo: () => Promise.resolve(),
	updateMetaInfo: vi.fn(),
}))
vi.mock('@/utils/resource', () => ({
	submitResource,
	reportAutosaveError: vi.fn(),
}))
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

describe('the batch form takes instructors from People', () => {
	it('edits the Editors and saves People, not the derived instructors', async () => {
		const batch = reactive({ data: {}, reload: vi.fn() })
		const form = withSetup(() =>
			useBatchForm(
				() => 'cohort-1',
				batch as never,
				() => true
			)
		)
		await flushPromises()
		expect(form.instructors.value).toEqual(['ada@example.com'])
		expect(form.isDirty.value).toBe(false)

		form.instructors.value = ['ada@example.com', 'cora@example.com']
		await nextTick()
		expect(form.isDirty.value).toBe(true)
		await form.submit()

		const payload = submitResource.mock.calls[0][1]
		expect(payload.people).toEqual([
			{ member: 'ada@example.com', role: 'Editor' },
			{ member: 'cora@example.com', role: 'Editor' },
		])
		expect(payload).not.toHaveProperty('instructors')
	})
})
