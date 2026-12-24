import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'

const QUIZ_URL = 'lms.lms.doctype.lms_quiz.lms_quiz.get_quiz_with_questions'
const ATTEMPT_URL =
	'lms.lms.doctype.lms_quiz_attempt.lms_quiz_attempt.start_quiz_attempt'
const ATTEMPTS_URL =
	'lms.lms.doctype.lms_quiz_submission.lms_quiz_submission.get_own_attempts'
const SUBMIT_URL = 'lms.lms.doctype.lms_quiz.lms_quiz.submit_quiz'

const { server } = vi.hoisted(() => ({
	server: {
		quiz: 'quiz-a',
		neverLoads: false,
		start: null as Record<string, unknown> | null,
		quizFields: {} as Record<string, unknown>,
		questionCount: 1,
		submits: [] as Record<string, unknown>[],
	},
}))

const respond = (req: MockRequest) => {
	const method = methodOf(req).split('?')[0]
	if (method === QUIZ_URL) {
		if (server.neverLoads) return new Promise<never>(() => {})
		return message(quizFixture(server.quiz))
	}
	if (method === ATTEMPTS_URL) return message([])
	if (method === ATTEMPT_URL) {
		const { quiz } = quizFixture(server.quiz)
		return message(
			server.start ?? {
				questions: quiz.questions.map((row) => row.question),
				questions_by_name: {},
				seconds_left: null,
			},
		)
	}
	if (method === SUBMIT_URL) {
		server.submits.push(JSON.parse(req.data))
		return message({ pass: false, percentage: 0, score: 0, score_out_of: 1 })
	}
	return message({})
}

// `duration` is in minutes. `show_answers` off, so a submit waits 500ms first.
const quizFixture = (name: string) => {
	const names = Array.from(
		{ length: server.questionCount },
		(_, index) => `${name}-q${index + 1}`,
	)
	return {
		quiz: {
			name,
			title: name,
			duration: 1,
			show_answers: 0,
			max_attempts: 0,
			questions: names.map((question) => ({ question })),
			...server.quizFields,
		},
		questions_by_name: Object.fromEntries(
			names.map((question) => [
				question,
				{
					name: question,
					question: 'Pick a',
					type: 'Choices',
					multiple: 0,
					option_1: 'a',
					option_2: 'b',
					is_correct_1: 1,
					is_correct_2: 0,
				},
			]),
		),
	}
}

vi.mock('frappe-ui', async (importOriginal) => {
	const passthrough = { template: '<div><slot /></div>' }
	return {
		...(await importOriginal<typeof import('frappe-ui')>()),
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
vi.mock('@/stores/user', () => ({ usersStore: () => ({ userResource: {} }) }))
vi.mock('@/translation', () => ({ default: () => {} }))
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
import { installFrappe, message, methodOf } from './helpers/frappe'
import type { MockRequest } from './helpers/frappe'
import { FrappeVue, useFrappeGetCall } from '@/data'
import { mountBlock } from '@/utils/blockMount'
import type { FrappeConfig } from '@/data'
import { isQuestionValid } from '@/utils/quizQuestion'
import type { UiType } from '@/utils/quizQuestion'
import { quizScheduleNotice } from '@/utils/quizSchedule'

let frappe: FrappeConfig
const mountQuiz = (quizName = 'quiz-a') =>
	mount(Quiz, {
		props: { quizName },
		global: {
			plugins: [[FrappeVue, frappe]],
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
	let requests: MockRequest[]
	beforeEach(() => {
		;({ frappe, requests } = installFrappe(respond))
		Object.assign(server, {
			quiz: 'quiz-a',
			neverLoads: false,
			start: null,
			quizFields: {},
			questionCount: 1,
		})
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
			]),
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

	it('sends the draft answers with the submit, then drops the draft', async () => {
		const { vm } = await started()
		vm.markAnswer(1)
		await vi.advanceTimersByTimeAsync(60_500)
		expect(server.submits[0].results).toContain('"answer":["a"]')
		expect(vm.quizSubmission.data).toMatchObject({ pass: false })
		expect(localStorage.length).toBe(0)
	})

	it('shows the recorded result of an attempt whose time ran out, with no timer', async () => {
		server.start = {
			expired_result: {
				is_open_ended: 0,
				pass: false,
				percentage: 0,
				score: 0,
				score_out_of: 1,
			},
		}
		const { vm } = await started()
		expect(vm.quizSubmission.data).toMatchObject({ score_out_of: 1 })
		// Past the SDK's dedupe window, so only a countdown would be left.
		await vi.advanceTimersByTimeAsync(2000)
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
		// Past the SDK's dedupe window, so only a countdown would be left.
		await vi.advanceTimersByTimeAsync(2000)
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
	it('reads the quiz with GET and starts and submits it with POST', async () => {
		await started()
		await vi.advanceTimersByTimeAsync(60_500)
		const verbs = requests.map((req) => [req.method, methodOf(req)])
		expect(verbs).toEqual([
			['GET', QUIZ_URL],
			['POST', ATTEMPT_URL],
			['POST', SUBMIT_URL],
		])
	})

	it('has its questions when a remount is served from the cache', async () => {
		mountQuiz().unmount()
		await flushPromises()
		const { vm } = await started()
		expect(requests.filter((req) => methodOf(req) === QUIZ_URL)).toHaveLength(1)
		expect(vm.activeQuestion).toBe(1)
	})
})

describe('a quiz attempt moving between questions', () => {
	beforeEach(() => {
		;({ frappe } = installFrappe(respond))
		Object.assign(server, { quiz: 'quiz-a', quizFields: {}, questionCount: 2 })
		server.start = null
	})

	it('leaves the target blank when leaving the last question, and restores the answer on return', async () => {
		const { vm } = await started()
		vm.goTo(2)
		vm.markAnswer(2)
		vm.goTo(1)
		await flushPromises()
		expect(vm.selectedOptions.every((picked: number) => !picked)).toBe(true)

		vm.goTo(2)
		await flushPromises()
		expect(vm.selectedOptions.slice(0, 2)).toEqual([0, 1])
	})

	it('keeps the answer and counts it as attempted when its own step is chosen', async () => {
		const { vm } = await started()
		vm.markAnswer(2)
		vm.goTo(1)
		expect(vm.selectedOptions.slice(0, 2)).toEqual([0, 1])
		expect(vm.attemptedQuestions).toEqual([1])
	})
})

describe('a quiz attempt history', () => {
	let requests: MockRequest[]
	const attemptReads = () =>
		requests.filter((req) => methodOf(req).split('?')[0] === ATTEMPTS_URL)
	beforeEach(() => {
		;({ frappe, requests } = installFrappe(respond))
		Object.assign(server, { quiz: 'quiz-a', quizFields: {}, questionCount: 1 })
		server.start = null
	})

	it('is read for an unlimited quiz that shows its history', async () => {
		server.quizFields = { show_submission_history: 1 }
		mountQuiz()
		await flushPromises()
		expect(attemptReads()).toHaveLength(1)
	})

	it('is not read when the quiz needs no attempts', async () => {
		mountQuiz()
		await flushPromises()
		expect(attemptReads()).toHaveLength(0)
	})

	it('loads a personal pick with an attempt limit once, not forever', async () => {
		server.quizFields = { personal_pick: 1, max_attempts: 2 }
		mountQuiz()
		await flushPromises()
		await flushPromises()
		expect(
			requests.filter((req) => methodOf(req).split('?')[0] === QUIZ_URL),
		).toHaveLength(1)
	})
})

describe('an in-lesson block', () => {
	// A block is its own Vue app, so it would otherwise read into a cache the page never revalidates.
	it('reads through the page SDK and its cache', async () => {
		const { frappe } = installFrappe(() => message('first'))
		const Probe = defineComponent({
			setup() {
				const { data } = useFrappeGetCall('lms.probe')
				return () => h('span', data.value?.message)
			},
		})
		const el = document.createElement('div')
		const app = mountBlock(el, Probe, {})
		await flushPromises()
		expect(el.textContent).toBe('first')
		await frappe.mutate(
			['lms.probe', {}],
			{ message: 'second' },
			{ revalidate: false },
		)
		await flushPromises()
		expect(el.textContent).toBe('second')
		app.unmount()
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
		expect(isQuestionValid(question, uiType as UiType)).toBe(valid)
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
			quizScheduleNotice(scheduled('2026-11-01T10:00:00Z', null), NOW),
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
