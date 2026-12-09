import { describe, expect, it, vi } from 'vitest'
import { defineComponent, h, reactive } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'

const { submitResource } = vi.hoisted(() => ({ submitResource: vi.fn() }))

vi.mock('frappe-ui', () => ({
	createDocumentResource: () => {
		const serverDoc = () => ({
			name: 'python',
			title: 'Python',
			category: 'Programming',
			short_introduction: 'Intro',
			description: '<p>Course</p>',
			evaluator: 'eve@example.com',
			instructors: [{ instructor: 'ada@example.com' }],
			people: [
				{ member: 'ada@example.com', role: 'Editor' },
				{ member: 'eve@example.com', role: 'Grader' },
			],
		})
		return reactive({
			// What a Moderator's read returns: the evaluator's user ID.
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
import { useCourseForm } from '@/composables/useCourseForm'

describe('the course form names the evaluator by username', () => {
	it('shows the username and leaves the evaluator to People on save', async () => {
		const course = reactive({
			data: {
				instructors: [{ username: 'ada' }],
				evaluator: { username: 'eve', full_name: 'Eve' },
			},
			reload: vi.fn(),
		})
		let form!: ReturnType<typeof useCourseForm>
		mount(
			defineComponent({
				setup() {
					form = useCourseForm('python', course as never, () => true)
					return () => h('div')
				},
			})
		)
		await flushPromises()
		expect(form.evaluator.value).toBe('eve')

		form.resource.doc!.people = [{ member: 'ada@example.com', role: 'Editor' }]
		form.markDirty()
		await form.submit()

		const payload = submitResource.mock.calls[0][1]
		expect(payload.people).toEqual([
			{ member: 'ada@example.com', role: 'Editor' },
		])
		expect(payload).not.toHaveProperty('evaluator')
		expect(payload).not.toHaveProperty('instructors')
	})
})
