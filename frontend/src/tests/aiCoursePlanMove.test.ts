/**
 * When the plan renames an untitled course, the Plan tab hands over to the course page instead of
 * reloading the old name, and a lesson open in Change keeps the page until it is closed.
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { nextTick, reactive } from 'vue'

const server = vi.hoisted(() => ({ course: {} as Record<string, any> }))

vi.mock('frappe-ui', () => ({
	toast: { error: vi.fn() },
	Button: { template: '<button @click="$emit(\'click\')"><slot /></button>' },
	FormControl: { props: ['modelValue'], template: '<textarea :value="modelValue" />' },
	LoadingIndicator: { template: '<span />' },
	Tooltip: { template: '<span><slot /></span>' },
}))

import AICoursePlan from '@/components/Courses/AICoursePlan.vue'
import { COURSE_FORM } from '@/composables/useRecordForm'
import { BEFORE_COURSE_MOVE, COURSE_BUSY } from '@/utils/courseRename'
import { installFrappe, message, methodOf } from './helpers/frappe'

const course = (fields: Record<string, any> = {}) => ({
	name: 'untitled-course-2',
	title: 'Untitled course',
	status: 'Drafting',
	started: false,
	lessons: [],
	sources: [],
	documents: [],
	files: {},
	...fields,
})

const mountPlan = async () => {
	const { requests } = installFrappe(() => message({ ...server.course }))
	const page = reactive({ data: { name: 'untitled-course-2' }, reload: vi.fn() })
	const wrapper = mount(AICoursePlan, {
		props: { course: page as any },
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
	return { wrapper, page, requests }
}

afterEach(() => vi.useRealTimers())

describe('the Plan tab when the plan renames the course', () => {
	it('hands over to the course page instead of reloading the old name', async () => {
		vi.useFakeTimers({ toFake: ['setTimeout'] })
		server.course = course()
		const { page } = await mountPlan()
		const busy = vi.fn()
		window.addEventListener(COURSE_BUSY, busy)
		server.course = course({ name: 'handle-customer-data', status: 'Ready' })
		await vi.advanceTimersByTimeAsync(3000)
		await flushPromises()
		expect(page.reload).not.toHaveBeenCalled()
		expect(busy).toHaveBeenCalled()
		window.removeEventListener(COURSE_BUSY, busy)
	})

	it('saves the goal and the About text in one save before the move', async () => {
		vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
		server.course = course({ status: 'Ready' })
		const { wrapper, requests } = await mountPlan()
		const state = (wrapper.vm as any).$.setupState
		state.goal = 'Handle customer data safely'
		state.onAbout('Who this course is for')
		requests.length = 0
		const waits: Promise<unknown>[] = []
		window.dispatchEvent(
			new CustomEvent(BEFORE_COURSE_MOVE, { detail: { wait: (p: Promise<unknown>) => waits.push(p) } })
		)
		await Promise.all(waits)
		await vi.advanceTimersByTimeAsync(1000)
		const saves = requests.filter((req) => methodOf(req) === 'lms.lms.ai.api.save_ai_course')
		expect(saves).toHaveLength(1)
		expect(JSON.parse(saves[0].data)).toEqual({
			course: 'untitled-course-2',
			values: { description: 'Who this course is for', ai_goal: 'Handle customer data safely' },
		})
	})
})
