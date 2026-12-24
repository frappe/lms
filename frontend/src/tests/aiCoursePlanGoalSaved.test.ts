/**
 * The goal box saves as it is left and as the tab is: a goal typed before visiting Settings was
 * lost, and the rebuild after it drafted from the old goal.
 */
import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { reactive } from 'vue'

const calls = vi.hoisted(() => [] as [string, any][])
const course = vi.hoisted(() => ({ data: {} as Record<string, unknown> }))

// Rebuild always asks first; here the author says yes.
vi.mock('frappe-ui', () => ({
	dialog: {
		confirm: (options: any) => options.actions[0].onClick({ close: () => {} }),
	},
	toast: { error: vi.fn() },
	Button: { template: '<button><slot /></button>' },
	FormControl: {
		props: ['modelValue', 'ariaLabel'],
		emits: ['update:modelValue', 'blur'],
		template:
			'<textarea :aria-label="ariaLabel" :value="modelValue" @input="$emit(\'update:modelValue\', $event.target.value)" @blur="$emit(\'blur\')" />',
	},
	LoadingIndicator: { template: '<span />' },
	Tooltip: { template: '<span><slot /></span>' },
}))

import AICoursePlan from '@/components/Courses/AICoursePlan.vue'
import { COURSE_FORM } from '@/composables/useRecordForm'
import { installFrappe, message, methodOf } from './helpers/frappe'

const mountPlan = async () => {
	course.data = {
		name: 'pdp',
		title: 'Protecting Personal Data',
		short_introduction: 'Line',
		ai_goal: 'Keep access need-to-know',
		status: 'Ready',
		lessons: [],
		sources: [],
		documents: [],
		files: {},
	}
	calls.length = 0
	installFrappe((req) => {
		const args = JSON.parse(req.data || '{}')
		calls.push([methodOf(req), args])
		return message({ ...course.data, ...(args.values || {}) })
	})
	const wrapper = mount(AICoursePlan, {
		props: { course: reactive({ data: { name: 'pdp' }, reload: vi.fn() }) as any },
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

const goalBox = (wrapper: any) =>
	wrapper.find('textarea[aria-label="What should learners be able to do?"]')

const goalSaves = () =>
	calls.filter(([method, args]) => method.endsWith('save_ai_course') && args.values.ai_goal)

describe('The goal on the Plan tab', () => {
	it('saves when the box is left', async () => {
		const wrapper = await mountPlan()
		await goalBox(wrapper).setValue('Keep access need-to-know. Ask consent for direct marketing.')
		await goalBox(wrapper).trigger('blur')
		await flushPromises()
		expect(goalSaves()).toHaveLength(1)
		expect(goalSaves()[0][1].values.ai_goal).toContain('direct marketing')
	})

	it('saves when the tab is left, so a rebuild later drafts from it', async () => {
		const wrapper = await mountPlan()
		await goalBox(wrapper).setValue('Keep access need-to-know. Keep data only as long as the ROPA says.')
		wrapper.unmount()
		await flushPromises()
		expect(goalSaves()).toHaveLength(1)
		expect(goalSaves()[0][1].values.ai_goal).toContain('ROPA')
	})

	it('sends the goal once when the tab is left while its blur save is on its way', async () => {
		const wrapper = await mountPlan()
		await goalBox(wrapper).setValue('Keep access need-to-know. Report breaches at once.')
		await goalBox(wrapper).trigger('blur')
		wrapper.unmount()
		await flushPromises()
		expect(goalSaves()).toHaveLength(1)
	})

	it('sends the goal once when the tab switches before the box is left', async () => {
		const wrapper = await mountPlan()
		const box = goalBox(wrapper)
		await box.setValue('Keep access need-to-know. Report breaches at once.')
		wrapper.unmount()
		await box.trigger('blur')
		await flushPromises()
		expect(goalSaves()).toHaveLength(1)
	})

	it('drafts from the goal once its blur save is in, without saving it twice', async () => {
		const wrapper = await mountPlan()
		await goalBox(wrapper).setValue('Keep access need-to-know. Report breaches at once.')
		await goalBox(wrapper).trigger('blur')
		await wrapper.find('[data-testid="rebuild"]').trigger('click')
		await flushPromises()
		expect(goalSaves()).toHaveLength(1)
		const methods = calls.map(([method]) => method)
		expect(methods.indexOf('lms.lms.ai.api.draft_plan')).toBeGreaterThan(
			methods.indexOf('lms.lms.ai.api.save_ai_course')
		)
	})

	it('saves nothing when the goal did not change', async () => {
		const wrapper = await mountPlan()
		await goalBox(wrapper).trigger('blur')
		wrapper.unmount()
		await flushPromises()
		expect(goalSaves()).toHaveLength(0)
	})
})
