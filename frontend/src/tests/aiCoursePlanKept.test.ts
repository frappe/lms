/**
 * A course that learners have started can still be rebuilt, after a warning that its learners'
 * progress is undone; a draft that failed says so above the lessons, never instead of them.
 */
import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { reactive } from 'vue'

const course = vi.hoisted(() => ({ data: {} as Record<string, unknown> }))

vi.mock('frappe-ui', () => ({
	call: vi.fn(async () => course.data),
	toast: { error: vi.fn() },
	Button: { template: '<button><slot /></button>' },
	FormControl: {
		props: ['disabled'],
		template: '<div data-testid="field" :data-disabled="String(!!disabled)" />',
	},
	LoadingIndicator: { template: '<span />' },
	Tooltip: { template: '<span><slot /></span>' },
}))

import AICoursePlan from '@/components/Courses/AICoursePlan.vue'
import { COURSE_FORM } from '@/composables/useRecordForm'

const lesson = {
	name: 'L1',
	title: 'Your Part in ISMS',
	kind: 'lumi',
	data: { points: [], minutes: 8 },
}

const mountPlan = async (values: Record<string, unknown>) => {
	course.data = {
		name: 'isms',
		title: 'ISMS Refresher',
		short_introduction: 'Line',
		ai_goal: 'Keep data safe',
		status: 'Ready',
		lessons: [lesson],
		sources: [],
		documents: [],
		files: {},
		...values,
	}
	const wrapper = mount(AICoursePlan, {
		props: {
			course: reactive({ data: { name: 'isms' }, reload: vi.fn() }) as any,
		},
		global: {
			provide: { [COURSE_FORM as symbol]: { resource: { doc: reactive({}) } } },
			mocks: { __: (globalThis as any).__ },
			stubs: {
				CharacterAvatar: true,
				AddMaterialMenu: true,
				CourseOutline: {
					props: ['courseName', 'editorLinks'],
					template: '<div data-testid="outline" :data-course="courseName" :data-editor-links="editorLinks" />',
				},
				MaterialList: true,
				CategoryField: true,
				RichTextField: true,
			},
		},
	})
	await flushPromises()
	return wrapper
}

describe('AI course Plan tab, once the plan is in place', () => {
	it('still offers the rebuild after learners have started', async () => {
		const wrapper = await mountPlan({ started: true, started_learners: 3 })
		expect(wrapper.text()).toContain('Rebuild the plan')
		// The goal stays open: a rebuild saves it.
		expect(
			wrapper
				.findAll('[data-testid="field"]')
				.some((field) => field.attributes('data-disabled') === 'true')
		).toBe(false)
	})

	it('offers the rebuild while nobody has started', async () => {
		const wrapper = await mountPlan({ started: false })
		expect(wrapper.text()).toContain('Rebuild the plan')
	})

	it('keeps the lessons on the page when a draft failed', async () => {
		const wrapper = await mountPlan({
			draft_error: 'The plan did not come through. Press Build again.',
		})
		expect(wrapper.text()).toContain('The plan did not come through.')
		expect(wrapper.find('[data-testid="outline"]').exists()).toBe(true)
	})
})
