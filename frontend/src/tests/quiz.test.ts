import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'

const QUIZ_URL = 'lms.lms.doctype.lms_quiz.lms_quiz.get_quiz_with_questions'
const ATTEMPT_URL =
	'lms.lms.doctype.lms_quiz_attempt.lms_quiz_attempt.start_quiz_attempt'
const SUBMIT_URL = 'lms.lms.doctype.lms_quiz.lms_quiz.submit_quiz'

const { server } = vi.hoisted(() => ({
	server: {
		quiz: 'quiz-a',
		neverLoads: false,
		start: null as Record<string, unknown> | null,
		submits: [] as Record<string, unknown>[],
	},
}))

// `duration` is in minutes. `show_answers` off, so a submit waits 500ms first.
const quizFixture = (name: string) => ({
	quiz: {
		name,
		title: name,
		duration: 1,
		show_answers: 0,
		max_attempts: 0,
		questions: [{ question: `${name}-q1` }],
	},
	questions_by_name: {
		[`${name}-q1`]: {
			name: `${name}-q1`,
			question: 'Pick a',
			type: 'Choices',
			multiple: 0,
			option_1: 'a',
			option_2: 'b',
			is_correct_1: 1,
			is_correct_2: 0,
		},
	},
})

vi.mock('frappe-ui', async () => {
	const { reactive } = await import('vue')
	const createResource = (options: any) => {
		const resource: any = reactive({
			data: null,
			loading: false,
			reload: async () => {
				if (options.url !== QUIZ_URL) return resource.data
				await Promise.resolve()
				if (server.neverLoads) return new Promise(() => {})
				const raw = structuredClone(quizFixture(server.quiz))
				resource.data = options.transform?.(raw) ?? raw
				options.onSuccess?.(raw)
				return resource.data
			},
			submit: (values: any, handlers: any) => {
				if (options.url === ATTEMPT_URL) {
					const { quiz } = quizFixture(server.quiz)
					return handlers?.onSuccess?.(
						server.start ?? {
							questions: quiz.questions.map((row) => row.question),
							questions_by_name: {},
							seconds_left: null,
						}
					)
				}
				if (options.url === SUBMIT_URL) server.submits.push(values)
				handlers?.onSuccess?.({})
			},
			setData: (data: unknown) => {
				resource.data = data
			},
			abort: () => {},
			reset: () => {
				resource.data = null
			},
		})
		resource.fetch = resource.reload
		if (options.auto) void resource.reload()
		return resource
	}
	const passthrough = { template: '<div><slot /></div>' }
	return {
		createResource,
		call: vi.fn(),
		toast: { warning: vi.fn(), error: vi.fn(), success: vi.fn() },
		Button: passthrough,
		Badge: passthrough,
		Checkbox: passthrough,
		Radio: passthrough,
		RadioGroup: passthrough,
		Dialog: { props: ['open'], template: '<div v-if="open"><slot /></div>' },
		FormControl: passthrough,
		LoadingIndicator: passthrough,
		Progress: passthrough,
		Skeleton: passthrough,
	}
})
vi.mock('@/components/ProgressBar.vue', () => ({
	default: { template: '<div />' },
}))
vi.mock('@/components/ResponsiveListView.vue', () => ({
	default: { template: '<div />' },
}))
vi.mock('@/components/RichTextEditor.vue', () => ({
	default: { template: '<div />' },
}))

import Quiz from '@/components/Quiz.vue'
import { isQuestionValid } from '@/utils/quizQuestion'
import { quizScheduleNotice } from '@/utils/quizSchedule'

const mountQuiz = (quizName = 'quiz-a') =>
	mount(Quiz, {
		props: { quizName },
		global: {
			provide: { $user: { data: { name: 'student@example.com' } } },
			stubs: { teleport: true },
		},
	})

const started = async (quizName = 'quiz-a') => {
	const wrapper = mountQuiz(quizName)
	await flushPromises()
	const vm = wrapper.vm as any
	vm.startQuiz()
	await flushPromises()
	return { wrapper, vm }
}

describe('a quiz attempt', () => {
	beforeEach(() => {
		Object.assign(server, { quiz: 'quiz-a', neverLoads: false, start: null })
		server.submits.length = 0
		vi.useFakeTimers()
	})
	afterEach(() => vi.useRealTimers())

	it('starts on the first question with the time the server has left', async () => {
		server.start = {
			questions: ['quiz-a-q1'],
			questions_by_name: {},
			seconds_left: 42,
		}
		const { vm } = await started()
		expect(vm.activeQuestion).toBe(1)
		expect(vm.timer).toBe(42)
	})

	it('reopens past the questions already checked, and keeps their answers', async () => {
		const question = { type: 'Choices', question: 'Pick', option_1: 'a' }
		server.start = {
			questions: ['quiz-a-q1', 'quiz-a-q2'],
			questions_by_name: { 'quiz-a-q2': { ...question, name: 'quiz-a-q2' } },
			seconds_left: null,
			checked: ['quiz-a-q1'],
			resumed: true,
		}
		const mounted = await started()
		mounted.wrapper.unmount()
		const key = Object.keys(localStorage)[0]
		localStorage.setItem(
			key,
			JSON.stringify([
				{ question_name: 'quiz-a-q1', answer: ['a'] },
				{ question_name: 'left-over', answer: ['b'] },
			])
		)
		const { vm } = await started()
		expect(vm.activeQuestion).toBe(2)
		expect(JSON.parse(localStorage.getItem(key)!)).toEqual([
			{ question_name: 'quiz-a-q1', answer: ['a'] },
		])
	})

	it('submits once the timer runs out, as timer_expired', async () => {
		await started()
		await vi.advanceTimersByTimeAsync(60_000)
		expect(server.submits).toEqual([])
		await vi.advanceTimersByTimeAsync(500)
		expect(server.submits).toEqual([
			expect.objectContaining({ submission_reason: 'timer_expired' }),
		])
	})

	it('shows the recorded result of an attempt whose time ran out, with no timer', async () => {
		server.start = {
			expired_result: {
				is_open_ended: 0,
				percentage: 0,
				score: 0,
				score_out_of: 1,
			},
		}
		const { vm } = await started()
		expect(vm.quizSubmission.data).toMatchObject({ score_out_of: 1 })
		expect(vi.getTimerCount()).toBe(0)
	})

	it('runs one countdown when started twice', async () => {
		const { vm } = await started()
		const timers = vi.getTimerCount()
		vm.startQuiz()
		await flushPromises()
		expect(vi.getTimerCount()).toBe(timers)
	})

	// #2559: an abandoned quiz's interval submitted on expiry and credited the lesson then open.
	it('submits nothing after it is unmounted', async () => {
		const { wrapper } = await started()
		await vi.advanceTimersByTimeAsync(60_000)
		wrapper.unmount()
		expect(vi.getTimerCount()).toBe(0)
		await vi.advanceTimersByTimeAsync(90_000)
		expect(server.submits).toEqual([])
	})

	// A lesson's quiz is reused without a key, so the next lesson's quiz kept the last one's state.
	it('starts the next quiz clean when the instance is reused', async () => {
		const { wrapper, vm } = await started()
		vm.markAnswer(1)
		vm.markForReview(true, 1)
		await flushPromises()

		server.quiz = 'quiz-b'
		await wrapper.setProps({ quizName: 'quiz-b' })
		await flushPromises()
		expect(vm.activeQuestion).toBe(0)
		expect(vm.reviewQuestions).toEqual([])
		expect(vm.attemptedQuestions).toEqual([])
		expect(vi.getTimerCount()).toBe(0)
	})

	it('survives a quiz change before the first quiz has loaded', async () => {
		server.neverLoads = true
		const wrapper = mountQuiz()
		await flushPromises()
		server.neverLoads = false
		server.quiz = 'quiz-b'
		await wrapper.setProps({ quizName: 'quiz-b' })
		await flushPromises()
		expect((wrapper.vm as any).quiz.data?.name).toBe('quiz-b')
	})
})

describe('a quiz question', () => {
	// The server stores a Multiple question with one right answer as Single.
	it.each([
		[{ is_correct_1: 1 }, 'multiple', false],
		[{ is_correct_1: 1, is_correct_2: 1 }, 'multiple', true],
		[{ is_correct_1: 1 }, 'single', true],
		[{}, 'single', false],
	])('%o as %s is valid: %s', (correct, uiType, valid) => {
		const question = {
			question: '<p>2+2?</p>',
			option_1: 'four',
			option_2: 'five',
			...correct,
		}
		expect(isQuestionValid(question, uiType)).toBe(valid)
	})
})

describe('quizScheduleNotice', () => {
	const NOW = new Date('2026-11-05T15:00:00Z')
	const scheduled = (start: string | null, end: string | null) => ({
		enable_scheduling: 1 as const,
		schedule_start_iso: start,
		schedule_end_iso: end,
	})

	it('says nothing without a schedule or a closing date', () => {
		expect(quizScheduleNotice({ enable_scheduling: 0 }, NOW)).toBeNull()
		expect(
			quizScheduleNotice(scheduled('2026-11-01T10:00:00Z', null), NOW)
		).toBeNull()
	})

	it.each([
		['2026-11-17T10:00:00Z', null, 'not_started'],
		['2026-11-01T10:00:00Z', '2026-11-09T18:00:00Z', 'open'],
		[null, '2026-11-06T09:00:00Z', 'closing_soon'],
		[null, '2026-11-03T18:00:00Z', 'ended'],
	])('a quiz from %s to %s is %s', (start, end, state) => {
		expect(quizScheduleNotice(scheduled(start, end), NOW)?.state).toBe(state)
	})
})
