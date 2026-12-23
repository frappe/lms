/**
 * The Plan tab offers goals drafted from the course's material, as the new course page does: when
 * new material is read, or on asking. A course learners have started is changed the same way, and
 * its rebuild asks first, since the new plan undoes their progress.
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { reactive } from 'vue'

const server = vi.hoisted(() => ({
	course: {} as Record<string, any>,
	calls: [] as string[],
	bodies: {} as Record<string, string>,
}))
const dialogs = vi.hoisted(() => ({ create: vi.fn() }))

vi.mock('frappe-ui', () => ({
	dialog: { confirm: dialogs.create },
	toast: { error: vi.fn() },
	Button: { template: '<button @click="$emit(\'click\')"><slot /></button>' },
	FormControl: {
		props: ['modelValue'],
		template: '<textarea class="goal" :value="modelValue" />',
	},
	LoadingIndicator: { template: '<span />' },
	Tooltip: { template: '<span><slot /></span>' },
}))

import AICoursePlan from '@/components/Courses/AICoursePlan.vue'
import { COURSE_FORM } from '@/composables/useRecordForm'
import { installFrappe, message, methodOf } from './helpers/frappe'

const respond = (method: string) => {
	if (method.endsWith('suggest_outcome')) return 'S1'
	if (method.endsWith('outcome_state'))
		return {
			running: false,
			options: [
				{ label: 'Report a breach', outcome: 'Report a data breach to the security team within an hour.' },
				{ label: 'Handle a request', outcome: 'Answer a request for personal data within the deadline.' },
			],
			error: '',
		}
	return { ...server.course }
}

const course = (fields: Record<string, any> = {}) => ({
	name: 'data-handling',
	title: 'Data handling',
	short_introduction: '',
	ai_goal: '',
	status: 'Ready',
	started: false,
	lessons: [],
	sources: [{ title: 'Data Protection Policy', status: 'Ready', pages: 19 }],
	documents: [],
	files: {},
	...fields,
})

const mountPlan = async () => {
	installFrappe((req) => {
		server.calls.push(methodOf(req))
		server.bodies[methodOf(req)] = req.data
		return message(respond(methodOf(req)))
	})
	const wrapper = mount(AICoursePlan, {
		props: { course: reactive({ data: { name: 'data-handling' }, reload: vi.fn() }) as any },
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

afterEach(() => {
	server.calls = []
	vi.useRealTimers()
})

describe('goals from the material on the Plan tab', () => {
	it('drafts goals on asking, and a pick fills the goal', async () => {
		vi.useFakeTimers({ toFake: ['setTimeout'] })
		server.course = course()
		const wrapper = await mountPlan()
		expect(server.calls).not.toContain('lms.lms.ai.api.suggest_outcome')

		await wrapper.get('[data-testid="suggest-goals"]').trigger('click')
		await vi.advanceTimersByTimeAsync(1500)
		await flushPromises()
		const options = wrapper.get('[data-testid="goal-options"]').findAll('button')
		expect(options).toHaveLength(2)

		await options[0].trigger('click')
		await flushPromises()
		expect((wrapper.get('textarea.goal').element as HTMLTextAreaElement).value).toBe(
			'Report a data breach to the security team within an hour.'
		)
		expect(wrapper.find('[data-testid="goal-options"]').exists()).toBe(false)
	})

	it('offers goals by itself once new material is read', async () => {
		vi.useFakeTimers({ toFake: ['setTimeout'] })
		server.course = course({ sources: [{ title: 'Data Breach Procedure', status: 'Reading' }] })
		await mountPlan()
		server.course = course()
		// The page looks again while material is read.
		await vi.advanceTimersByTimeAsync(2000)
		await flushPromises()
		expect(server.calls).toContain('lms.lms.ai.api.suggest_outcome')
	})

	it('keeps a started course open to change, and asks before a rebuild resets progress', async () => {
		server.course = course({ started: true, started_learners: 2, ai_goal: 'Handle data safely', lessons: [{ name: 'L1' }] })
		const wrapper = await mountPlan()
		expect(wrapper.findComponent({ name: 'AddMaterialMenu' }).exists()).toBe(true)
		expect(wrapper.find('[data-testid="suggest-goals"]').exists()).toBe(true)

		await wrapper.get('[data-testid="rebuild"]').trigger('click')
		expect(server.calls).not.toContain('lms.lms.ai.api.draft_plan')
		const dialog = dialogs.create.mock.calls[0][0]
		expect(dialog.message).toContain("2 learners' progress is reset")

		dialog.actions[0].onClick({ close: vi.fn() })
		await flushPromises()
		expect(JSON.parse(server.bodies['lms.lms.ai.api.draft_plan'])).toEqual({
			course: 'data-handling',
			reset_progress: 1,
		})
	})
})
