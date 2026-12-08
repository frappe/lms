/**
 * Each lesson row on the Plan tab has two icons: change it, or remove it after confirming.
 * Finish has neither.
 */
import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { reactive } from 'vue'

const state = vi.hoisted(() => ({
	calls: [] as [string, any][],
	dialogs: [] as any[],
}))

const course = (lessons: string[]) => ({
	name: 'posh',
	title: 'POSH',
	short_introduction: '',
	ai_goal: 'Know the policy',
	status: 'Ready',
	sources: [],
	documents: [],
	files: {},
	lessons: lessons.map((name) => ({
		name,
		title: name === 'L4' ? 'Finish' : `Lesson ${name}`,
		kind: name === 'L4' ? 'finish' : 'lesson',
	})),
})

vi.mock('frappe-ui', () => ({
	call: vi.fn(async (method: string, args: any) => {
		state.calls.push([method, args])
		return method.endsWith('remove_ai_lesson')
			? course(['L1', 'L4'])
			: course(['L1', 'L2', 'L4'])
	}),
	toast: { error: vi.fn() },
	Button: {
		props: ['label'],
		emits: ['click'],
		template: '<button @click="$emit(\'click\')">{{ label }}<slot name="icon" /><slot /></button>',
	},
	Tooltip: { template: '<span><slot /></span>' },
	FormControl: { template: '<div />' },
	LoadingIndicator: { template: '<span />' },
}))
vi.mock('@/utils/dialogs', () => ({
	createDialog: (options: any) => state.dialogs.push(options),
}))

import AICoursePlan from '@/components/Courses/AICoursePlan.vue'
import { COURSE_FORM } from '@/composables/useRecordForm'

const mountPlan = async () => {
	const wrapper = mount(AICoursePlan, {
		props: { course: reactive({ data: { name: 'posh' }, reload: vi.fn() }) as any },
		global: {
			provide: { [COURSE_FORM as symbol]: { resource: { doc: reactive({}) } } },
			mocks: { __: (globalThis as any).__ },
			stubs: {
				CharacterAvatar: true,
				AddMaterialMenu: true,
				MaterialList: true,
				AILessonDialog: true,
				CategoryField: true,
				RichTextField: true,
			},
		},
	})
	await flushPromises()
	return wrapper
}

const byLabel = (wrapper: any, label: string) =>
	wrapper.find(`button[aria-label="${label}"]`)

describe('Plan tab lesson rows', () => {
	it('gives each lesson a change and a remove icon, and Finish neither', async () => {
		const wrapper = await mountPlan()
		expect(byLabel(wrapper, 'Change Lesson L2').exists()).toBe(true)
		expect(byLabel(wrapper, 'Remove Lesson L2').exists()).toBe(true)
		expect(byLabel(wrapper, 'Remove Finish').exists()).toBe(false)
		expect(byLabel(wrapper, 'Change Finish').exists()).toBe(false)
	})

	it('removes a lesson only once the author confirms', async () => {
		const wrapper = await mountPlan()
		state.calls.length = 0
		await byLabel(wrapper, 'Remove Lesson L2').trigger('click')
		expect(state.calls).toEqual([])
		expect(state.dialogs.at(-1).title).toBe('Remove Lesson L2?')

		await state.dialogs.at(-1).actions[0].onClick({ close: () => {} })
		await flushPromises()
		expect(state.calls).toEqual([['lms.lms.ai.api.remove_ai_lesson', { lesson: 'L2' }]])
		expect(byLabel(wrapper, 'Remove Lesson L2').exists()).toBe(false)
	})
})
