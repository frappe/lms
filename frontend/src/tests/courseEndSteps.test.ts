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
	frappeRequest: ({ url, params }: { url: string; params: unknown }) =>
		call(url, params),
	toast: { success: vi.fn(), error: vi.fn() },
}))
vi.mock('@/utils/doctypePermissions', () => ({
	hasDoctypePermission: () => true,
}))

import CourseEndSteps from '@/components/Courses/CourseEndSteps.vue'
import CourseFinish from '@/components/Courses/CourseFinish.vue'
import { useCourseEndSteps } from '@/composables/useCourseEndSteps'
import { markLessonProgress } from '@/utils/markLessonProgress'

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
		if (method.endsWith('my_course_summary'))
			return Promise.resolve(state.current)
		if (method.endsWith('acknowledge_course')) {
			state.current = {
				...(state.current as object),
				acknowledged_on: '2026-12-08',
			}
			return Promise.resolve({})
		}
		if (method.endsWith('get_own_review')) return Promise.resolve(null)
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

	it('stays hidden until every lesson is done', async () => {
		const wrapper = await mountSteps('fire-a', {
			current: summary({ passing_score: 80, score: 0 }),
		})
		expect(wrapper.find('[data-testid="course-end-steps"]').exists()).toBe(false)
		expect(wrapper.find('[data-testid="end-step-rate"]').exists()).toBe(false)
	})

	it('keeps the sign-off locked until the learner confirms', async () => {
		const wrapper = await mountSteps('fire-a2', {
			current: summary({
				requirements: { lessons: true, acknowledgement: false, sign_off: false },
			}),
		})
		expect(wrapper.get('[data-testid="end-step-sign_off"]').text()).toContain('Required')
		expect(wrapper.get('[data-testid="end-step-rate"]').text()).toContain('Optional')
	})

	it('opens the confirmation once every lesson is done, then waits for the sign-off', async () => {
		const state = {
			current: summary({
				requirements: {
					lessons: true,
					acknowledgement: false,
					sign_off: false,
				},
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
		expect(wrapper.get('[data-testid="end-step-sign_off"]').text()).toContain(
			'Waiting'
		)
		expect(wrapper.text()).toContain('Your trainer checks this with you')
	})

	it('shows only the rating for a course with no required steps', async () => {
		const wrapper = await mountSteps('fire-c', {
			current: summary({
				requirements: { lessons: true, acknowledgement: true, sign_off: true },
				require_acknowledgement: 0,
				require_sign_off: 0,
			}),
		})
		expect(
			wrapper.find('[data-testid="end-step-acknowledgement"]').exists()
		).toBe(false)
		expect(wrapper.find('[data-testid="end-step-sign_off"]').exists()).toBe(
			false
		)
		expect(wrapper.find('[data-testid="end-step-rate"]').exists()).toBe(true)
	})

	it('says the score falls short of the pass mark once every lesson is done', async () => {
		const wrapper = await mountSteps('fire-d', {
			current: summary({
				require_acknowledgement: 0,
				require_sign_off: 0,
				passing_score: 80,
				score: 20,
				requirements: {
					lessons: true,
					score: false,
					acknowledgement: true,
					sign_off: true,
				},
			}),
		})
		const step = wrapper.get('[data-testid="end-step-score"]')
		expect(step.text()).toContain('Score 80% or more')
		expect(step.text()).toContain('You have 20%')
		expect(wrapper.text()).toContain(
			'Try the parts with the lowest score again'
		)
	})

	const short = (course_score: number) =>
		summary({
			require_acknowledgement: 0,
			require_sign_off: 0,
			passing_score: 80,
			score: course_score,
			requirements: {
				lessons: true,
				score: course_score >= 80,
				acknowledgement: true,
				sign_off: true,
			},
		})

	// Guards "You have 60%" left in the sidebar after a retake: progress stays at 100.
	it('shows the new score after a quiz is taken again', async () => {
		const state = { current: short(60) }
		const wrapper = await mountSteps('fire-e', state)
		// The lesson page follows results; the sidebar's sheet is closed on a phone.
		const stop = useCourseEndSteps(() => 'fire-e').followResults(null)
		expect(wrapper.get('[data-testid="end-step-score"]').text()).toContain(
			'You have 60%'
		)

		state.current = short(90)
		window.history.pushState({}, '', '/lms/courses/fire-e/learn/1-2')
		markLessonProgress()
		await flushPromises()

		expect(wrapper.get('[data-testid="end-step-score"]').text()).not.toContain(
			'You have'
		)
		stop()
	})

	it('shows the new score after a role-play is graded', async () => {
		const handlers: Record<string, (data: unknown) => void> = {}
		const socket = {
			on: (event: string, handler: (data: unknown) => void) =>
				(handlers[event] = handler),
			off: vi.fn(),
		}
		const state = { current: short(60) }
		const wrapper = await mountSteps('fire-f', state)
		const stop = useCourseEndSteps(() => 'fire-f').followResults(
			socket as never
		)

		state.current = short(90)
		handlers.lms_lesson_graded({ course: 'another-course' })
		await flushPromises()
		expect(wrapper.get('[data-testid="end-step-score"]').text()).toContain(
			'You have 60%'
		)

		handlers.lms_lesson_graded({ course: 'fire-f' })
		await flushPromises()
		expect(wrapper.get('[data-testid="end-step-score"]').text()).not.toContain(
			'You have'
		)

		stop()
		expect(socket.off).toHaveBeenCalledWith(
			'lms_lesson_graded',
			expect.any(Function)
		)
	})

	// Guards "1 step left" for a learner under the pass mark: confirming did not complete the course.
	it('counts a short score with the confirmation as steps left', async () => {
		const state = {
			current: summary({
				require_sign_off: 0,
				passing_score: 80,
				score: 0,
				requirements: {
					lessons: true,
					score: false,
					acknowledgement: false,
					sign_off: true,
				},
			}),
		}
		const wrapper = await mountSteps('fire-h', state)
		const { stepsDue } = useCourseEndSteps(() => 'fire-h')
		expect(stepsDue.value).toBe(2)

		await wrapper
			.findAll('button')
			.find((button) => button.text() === 'I understand')!
			.trigger('click')
		await flushPromises()
		expect(stepsDue.value).toBe(1)
	})

	it('counts no step while lessons are left or a sign-off is awaited', async () => {
		await mountSteps('fire-i', {
			current: summary({ passing_score: 80, score: 0 }),
		})
		expect(useCourseEndSteps(() => 'fire-i').stepsDue.value).toBe(0)
	})

	// Guards an older course's Finish lesson still asking after the sidebar took the confirmation.
	it('tells an older Finish lesson that the sidebar confirmed', async () => {
		const state = {
			current: summary({
				lessons: [],
				score: 100,
				requirements: {
					lessons: true,
					score: true,
					acknowledgement: false,
					sign_off: false,
				},
			}),
		}
		const sidebar = await mountSteps('fire-g', state)
		const finish = mount(CourseFinish, {
			props: { course: 'fire-g' },
			global: { mocks: { __: (globalThis as any).__ } },
		})
		await flushPromises()
		expect(finish.text()).not.toContain('You confirmed this.')

		await sidebar
			.findAll('button')
			.find((button) => button.text() === 'I understand')!
			.trigger('click')
		await flushPromises()

		expect(finish.text()).toContain('You confirmed this.')
		expect(
			finish
				.findAll('button')
				.some((button) => button.text() === 'I understand')
		).toBe(false)
	})
})
