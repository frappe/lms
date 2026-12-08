// Guards the steps that close an AI course, now under its lessons instead of in a Finish lesson.
// Added on fix/lumi-learner-fixes.
import { describe, expect, it, vi, beforeEach } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'

const call = vi.fn()
vi.mock('frappe-ui', () => ({
	Button: {
		props: ['label'],
		emits: ['click'],
		template: `<button @click="$emit('click')">{{ label }}<slot /></button>`,
	},
	FormControl: { template: '<textarea />' },
	Rating: { template: '<div />' },
	call: (...args: unknown[]) => call(...args),
	toast: { success: vi.fn(), error: vi.fn() },
}))
vi.mock('@/utils/doctypePermissions', () => ({ hasDoctypePermission: () => true }))

import CourseEndSteps from '@/components/Courses/CourseEndSteps.vue'

const summary = (overrides: Record<string, unknown> = {}) => ({
	status: 'In Progress',
	requirements: { lessons: false, acknowledgement: false, sign_off: false },
	require_acknowledgement: 1,
	require_sign_off: 1,
	acknowledged_on: null,
	signed_off_by: null,
	acknowledgement_text: 'I understand the fire safety policy.',
	...overrides,
})

const mountSteps = async (course: string, state: Record<string, unknown>) => {
	call.mockImplementation((method?: string) => {
		if (typeof method !== 'string') return Promise.resolve(null)
		if (method.endsWith('my_course_summary')) return Promise.resolve(state.current)
		if (method.endsWith('acknowledge_course')) {
			state.current = { ...(state.current as object), acknowledged_on: '2026-12-08' }
			return Promise.resolve({})
		}
		return Promise.resolve([])
	})
	const wrapper = mount(CourseEndSteps, {
		props: { courseName: course, progress: 50 },
		global: {
			provide: { $user: { data: { name: 'learner@example.com' } } },
			mocks: { __: (globalThis as any).__ },
		},
	})
	await flushPromises()
	return wrapper
}

describe('course end steps', () => {
	beforeEach(() => call.mockReset())

	it('lists the required steps locked until every lesson is done', async () => {
		const wrapper = await mountSteps('fire-a', { current: summary() })
		expect(wrapper.get('[data-testid="end-step-acknowledgement"]').text()).toContain('Required')
		expect(wrapper.get('[data-testid="end-step-sign_off"]').text()).toContain('Required')
		expect(wrapper.text()).toContain('These open when every lesson is done')
		expect(wrapper.text()).not.toContain('I understand the fire safety policy.')
		// Rating is open any time.
		expect(wrapper.get('[data-testid="end-step-rate"]').text()).toContain('Optional')
	})

	it('opens the confirmation once every lesson is done, then waits for the sign-off', async () => {
		const state = {
			current: summary({
				requirements: { lessons: true, acknowledgement: false, sign_off: false },
			}),
		}
		const wrapper = await mountSteps('fire-b', state)
		expect(wrapper.text()).toContain('I understand the fire safety policy.')

		const confirm = wrapper
			.findAll('button')
			.find((button) => button.text() === 'I understand')!
		await confirm.trigger('click')
		await flushPromises()

		expect(call).toHaveBeenCalledWith('lms.lms.ai.api.acknowledge_course', {
			course: 'fire-b',
		})
		expect(wrapper.get('[data-testid="end-step-sign_off"]').text()).toContain('Waiting')
		expect(wrapper.text()).toContain('Your trainer checks this with you')
	})

	it('shows only the rating for a course with no required steps', async () => {
		const wrapper = await mountSteps('fire-c', {
			current: summary({ require_acknowledgement: 0, require_sign_off: 0 }),
		})
		expect(wrapper.find('[data-testid="end-step-acknowledgement"]').exists()).toBe(false)
		expect(wrapper.find('[data-testid="end-step-sign_off"]').exists()).toBe(false)
		expect(wrapper.find('[data-testid="end-step-rate"]').exists()).toBe(true)
	})

	it('says the score falls short of the pass mark once every lesson is done', async () => {
		const wrapper = await mountSteps('fire-d', {
			current: summary({
				require_acknowledgement: 0,
				require_sign_off: 0,
				passing_score: 80,
				score: 20,
				requirements: { lessons: true, score: false, acknowledgement: true, sign_off: true },
			}),
		})
		const step = wrapper.get('[data-testid="end-step-score"]')
		expect(step.text()).toContain('Score 80% or more')
		expect(step.text()).toContain('You have 20%')
		expect(wrapper.text()).toContain('Try the parts with the lowest score again')
	})
})
