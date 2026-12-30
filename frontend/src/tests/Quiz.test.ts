import { flushPromises, mount } from '@vue/test-utils'
import type { VueWrapper } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import Quiz from '@/components/Quiz.vue'

const resourceState = vi.hoisted(() => ({
	cache: new Map<string, any>(),
	request: vi.fn(),
	// Every resource submit, by url. `request` only records reads.
	submits: [] as string[],
	response: null as any,
	// When set, the quiz request fails with this error instead of answering.
	quizError: null as any,
	// Per-option verdict check_answer returns: 1 correct, 2 partial, 0 wrong.
	checkAnswer: [] as unknown[],
	// What frappe.client.get_list answers for the learner's attempts.
	attempts: null as unknown[] | null,
	resources: new Set<any>(),
}))

vi.mock('frappe-ui', async () => {
	const { reactive } = await import('vue')

	const createResource = (options: any) => {
		const key = options.cache ? JSON.stringify(options.cache) : null
		const cached = key ? resourceState.cache.get(key) : null

		if (cached) {
			if (cached.auto) void cached.reload()
			return cached
		}

		let resource: any
		const reload = vi.fn(async () => {
			resource.loading = true
			const params = options.makeParams?.()
			resourceState.request(options.url, params)

			if (options.url === 'lms.lms.utils.get_quiz_with_questions') {
				// A reload loop would never settle; stop answering so its test fails instead of hanging.
				const quizReads = resourceState.request.mock.calls.filter(
					([url]) => url === options.url
				).length
				if (quizReads > 10) {
					resource.loading = false
					return null
				}
				// Match a real network response: let the remounted component finish setup before the cached resource's original callbacks run.
				await Promise.resolve()

				if (resourceState.quizError) {
					resource.error = resourceState.quizError
					resource.loading = false
					return null
				}

				const raw = structuredClone(resourceState.response)
				const transformed = options.transform?.(raw)
				resource.data = transformed == null ? raw : transformed
				options.onSuccess?.(raw)
			}

			if (options.url === 'frappe.client.get_list' && resourceState.attempts) {
				const raw = structuredClone(resourceState.attempts)
				const transformed = options.transform?.(raw)
				resource.data = transformed == null ? raw : transformed
			}

			resource.loading = false
			return resource.data
		})

		resource = reactive({
			auto: options.auto,
			data: null,
			error: null,
			loading: false,
			reload,
			fetch: reload,
			submit: vi.fn(async (_params: unknown, submitOptions?: any) => {
				resourceState.submits.push(options.url)
				if (options.url === 'lms.lms.doctype.lms_quiz.lms_quiz.check_answer') {
					submitOptions?.onSuccess?.(resourceState.checkAnswer)
				}
			}),
			reset: vi.fn(() => {
				resource.data = null
			}),
			abort: vi.fn(),
			url: options.url,
		})
		resourceState.resources.add(resource)

		if (key) resourceState.cache.set(key, resource)
		if (options.auto) void reload()
		return resource
	}

	const empty = { template: '<div><slot /></div>' }

	return {
		createResource,
		call: vi.fn(),
		toast: { warning: vi.fn(), error: vi.fn() },
		Button: {
			props: { disabled: { type: Boolean, default: false } },
			emits: ['click'],
			template: `<button type="button" :disabled="disabled" @click="$emit('click')"><slot /></button>`,
		},
		Badge: empty,
		// The option controls render their content through a `label` slot, so a
		// bare `<slot />` stub would drop every answer from the markup.
		Checkbox: {
			props: ['modelValue'],
			template: '<div><slot name="label" /><slot /></div>',
		},
		// `Radio` reaches its group through provide/inject and is meaningless
		// outside one, so the stubs keep that contract rather than flattening it.
		RadioGroup: {
			props: ['modelValue', 'name'],
			emits: ['update:modelValue'],
			provide(this: any) {
				return {
					pickRadio: (value: unknown) => this.$emit('update:modelValue', value),
				}
			},
			template: '<div><slot /></div>',
		},
		Radio: {
			props: ['value'],
			inject: ['pickRadio'],
			template:
				'<button type="button" class="radio-option" @click="pickRadio(value)"><slot name="label" /></button>',
		},
		Dialog: {
			props: ['open'],
			template: '<div v-if="open"><slot /></div>',
		},
		// A real textarea, so a text answer can be typed and read back.
		FormControl: {
			inheritAttrs: false,
			props: ['modelValue'],
			emits: ['update:modelValue'],
			template: `<div><textarea v-bind="$attrs" :value="modelValue ?? ''" @input="$emit('update:modelValue', $event.target.value)" /><slot /></div>`,
		},
		LoadingIndicator: empty,
		Progress: empty,
		Skeleton: empty,
	}
})

vi.mock('frappe-ui/experimental', () => ({
	ListView: { template: '<div><slot /></div>' },
}))

vi.mock('@/components/QuizAttempts.vue', () => ({
	default: {
		name: 'QuizAttempts',
		props: ['attempts', 'passMark', 'gradedLater'],
		template: '<div />',
	},
}))

vi.mock('@/components/ProgressBar.vue', () => ({
	default: { template: '<div />' },
}))

vi.mock('@/utils/sanitizeRichHTML', () => ({
	sanitizeRichHTML: (value: string) => value,
}))

vi.mock('@/utils/format', () => ({
	timeAgo: (value: string) => value,
}))

vi.stubGlobal('__', (value: string) => value)

// `String.format` is supplied by Frappe in the browser runtime.
String.prototype.format = function (...args: unknown[]) {
	return this.replace(/\{(\d+)\}/g, (_match: string, index: number) =>
		String(args[index]),
	)
}

const quizResponse = () => ({
	quiz: {
		name: 'QUIZ-1',
		title: 'Quiz cache regression',
		duration: 0,
		passing_percentage: 70,
		shuffle_questions: 0,
		show_answers: 0,
		show_submission_history: 0,
		questions: [
			{ question: 'Q1', marks: 1 },
			{ question: 'DELETED', marks: 1 },
		],
	},
	questions_by_name: {
		Q1: {
			name: 'Q1',
			question: 'Visible question body',
			type: 'Choices',
			multiple: 0,
			option_1: 'Correct answer',
			is_correct_1: 1,
		},
	},
})

let mountedQuizzes = 0

// A distinct idPrefix per mount, as mountBlock gives each lesson block.
const mountQuiz = (props: Record<string, unknown> = {}) =>
	mount(Quiz, {
		props: { quizName: 'QUIZ-1', ...props },
		global: {
			config: { idPrefix: `quiz-${++mountedQuizzes}` },
			provide: { $user: { data: { name: 'learner@example.com' } } },
			mocks: { __: (value: string) => value },
		},
	})

beforeEach(() => {
	resourceState.cache.clear()
	resourceState.request.mockReset()
	resourceState.submits.length = 0
	resourceState.response = quizResponse()
	resourceState.checkAnswer = []
	resourceState.quizError = null
	resourceState.attempts = null
	resourceState.resources.clear()
	localStorage.clear()
})

// Guards an empty quiz, or one whose questions no longer resolve, offering Start
// beside "no questions" and opening on nothing. Came with Start moving below the
// rules, out of the branch that excluded it. Added on quiz-share-link.
describe('Quiz with no questions', () => {
	it('offers no Start button and cannot be started', async () => {
		const response = quizResponse()
		response.quiz.questions = [{ question: 'DELETED', marks: 1 }]
		resourceState.response = response
		const wrapper = mountQuiz()
		await flushPromises()

		expect(wrapper.text()).toContain(
			'This quiz has no questions available yet.',
		)
		expect(
			wrapper.findAll('button').some((b) => b.text() === 'Start Quiz'),
		).toBe(false)
		;(wrapper.vm as any).startQuiz()
		expect((wrapper.vm as any).activeQuestion).toBe(0)
	})
})

// Guards a shared quiz link rendering a blank page for a student the server
// refuses. Added on quiz-no-access-message.
describe('Quiz that fails to load', () => {
	it('tells a student without access to ask their instructor', async () => {
		resourceState.quizError = { exc_type: 'PermissionError' }
		const wrapper = mountQuiz()
		await flushPromises()

		expect(wrapper.find('[data-testid="quiz-unavailable"]').exists()).toBe(true)
		expect(wrapper.text()).toContain("You don't have access to this quiz")
		expect(wrapper.text()).toContain('Ask your instructor to add you.')
		expect(
			wrapper.findAll('button').some((b) => b.text() === 'Try again'),
		).toBe(false)
	})

	it('offers a retry when the quiz fails for another reason', async () => {
		resourceState.quizError = { exc_type: 'ValidationError' }
		const wrapper = mountQuiz()
		await flushPromises()

		expect(wrapper.text()).toContain("This quiz couldn't load")
		const retry = wrapper
			.findAll('button')
			.find((b) => b.text() === 'Try again')
		expect(retry).toBeTruthy()

		resourceState.quizError = null
		await retry!.trigger('click')
		await flushPromises()
		expect(resourceState.request).toHaveBeenCalledTimes(2)
	})
})

describe('Quiz remount', () => {
	it('restores valid questions without extra requests after remounting the same quiz', async () => {
		const first = mountQuiz()
		await flushPromises()

		expect(first.text()).toContain('1 question')
		expect(first.text()).toContain('Start')
		expect(first.text()).not.toContain(
			'This quiz has no questions available yet.',
		)
		expect(resourceState.request).toHaveBeenCalledTimes(1)
		first.unmount()

		const second = mountQuiz()
		await flushPromises()

		expect(resourceState.request).toHaveBeenCalledTimes(2)
		expect(resourceState.request.mock.calls).toEqual([
			[
				'lms.lms.utils.get_quiz_with_questions',
				{ quiz: 'QUIZ-1', student_view: null },
			],
			[
				'lms.lms.utils.get_quiz_with_questions',
				{ quiz: 'QUIZ-1', student_view: null },
			],
		])
		expect(second.text()).toContain('1 question')
		expect(second.text()).toContain('Start')
		expect(second.text()).not.toContain(
			'This quiz has no questions available yet.',
		)

		const start = second
			.findAll('button')
			.find((button) => button.text() === 'Start Quiz')
		expect(start).toBeDefined()
		await start!.trigger('click')
		await flushPromises()

		expect(second.text()).toContain('Visible question body')
		expect(resourceState.request).toHaveBeenCalledTimes(2)
		second.unmount()
	})
})

const choicesQuizResponse = (count: number) => ({
	quiz: {
		name: 'QUIZ-1',
		title: 'Quiz pager states',
		duration: 0,
		passing_percentage: 70,
		shuffle_questions: 0,
		show_answers: 0,
		show_submission_history: 0,
		questions: Array.from({ length: count }, (_unused, index) => ({
			question: `Q${index + 1}`,
			marks: 1,
		})),
	},
	questions_by_name: Object.fromEntries(
		Array.from({ length: count }, (_unused, index) => [
			`Q${index + 1}`,
			{
				name: `Q${index + 1}`,
				question: `Question body ${index + 1}`,
				type: 'Choices',
				multiple: 0,
				option_1: `First option ${index + 1}`,
				is_correct_1: 1,
				option_2: `Second option ${index + 1}`,
			},
		]),
	),
})

const startQuiz = async (wrapper: VueWrapper<any>) => {
	const start = wrapper
		.findAll('button')
		.find((button) => button.text() === 'Start Quiz')
	expect(start).toBeDefined()
	await start!.trigger('click')
	await flushPromises()
}
describe('Quiz in an author preview', () => {
	beforeEach(() => {
		resourceState.response = choicesQuizResponse(1)
	})

	// Guards the lesson-only "Preview only" badge leaking onto the quiz form.
	// Came with this branch's quiz assessment card restyle.
	// Added on feat/assessment-visual-redesign; the badge marks lesson embeds.
	it('shows no Preview only badge on the authoring preview', async () => {
		const wrapper = mountQuiz({ preview: true })
		await flushPromises()

		// The start screen is one card with its own head; the header strip
		// comes back once the quiz is under way.
		expect(wrapper.text()).not.toContain('Preview only')
		wrapper.unmount()
	})

	// The quiz form's Preview mounts this as it ships, and the button is not the
	// only way in: a timed quiz auto-submits and proctoring submits on a
	// violation. That submission is real.
	it('writes nothing when a submit is triggered anyway', async () => {
		vi.useFakeTimers()
		try {
			const wrapper = mountQuiz({ preview: true })
			await flushPromises()
			await startQuiz(wrapper)
			resourceState.submits.length = 0
			;(wrapper.vm as any).submitQuiz('timeout')
			await vi.advanceTimersByTimeAsync(1000)
			await flushPromises()

			expect(resourceState.submits).not.toContain(
				'lms.lms.doctype.lms_quiz.lms_quiz.submit_quiz',
			)
			wrapper.unmount()
		} finally {
			vi.useRealTimers()
		}
	})
})

describe('Quiz choices', () => {
	// `Check` only renders when the quiz shows answers, and it is the only
	// caller of checkAnswer, so this is the one flow that reaches the verdict
	// markup at all.
	beforeEach(() => {
		const response = choicesQuizResponse(1)
		response.quiz.show_answers = 1
		resourceState.response = response
	})

	const pickFirstAndCheck = async (wrapper: VueWrapper<any>) => {
		await startQuiz(wrapper)
		await wrapper.findAll('input[type="radio"]')[0].trigger('change')
		const check = wrapper.findAll('button').find((b) => b.text() === 'Check')
		expect(check).toBeDefined()
		await check!.trigger('click')
		await flushPromises()
	}

	it('marks each option right or wrong once checked, keeping the labels', async () => {
		const wrapper = mountQuiz()
		await flushPromises()
		resourceState.checkAnswer = [1, 0]
		await pickFirstAndCheck(wrapper)

		expect(wrapper.text()).toContain('First option 1')
		expect(wrapper.text()).toContain('Second option 1')
		const firstOption = wrapper.findAll('label')[0]
		expect(firstOption.classes()).toContain('bg-surface-green-1')
		wrapper.unmount()
	})

	// Guards two quizzes asking the same question sharing one radio group.
	// Broke with this branch's quiz card restyle (radios named by question text).
	// Added on feat/assessment-visual-redesign when quizzes became lesson blocks.
	it('keeps two quizzes on one page in separate radio groups', async () => {
		const first = mountQuiz()
		const second = mountQuiz()
		await flushPromises()
		await startQuiz(first)
		await startQuiz(second)

		const nameOf = (wrapper: VueWrapper<any>) =>
			wrapper.find('input[type="radio"]').attributes('name')
		expect(nameOf(first)).not.toBe(nameOf(second))
		first.unmount()
		second.unmount()
	})
})

// Guards the last question's answer showing on the question the learner moves
// to: leaving the last question skipped clearing it.
describe('Quiz navigation from the last question', () => {
	const goTo = async (wrapper: VueWrapper<any>, label: string) => {
		await wrapper
			.findAll('button')
			.find((button) => button.text() === label)!
			.trigger('click')
		await flushPromises()
	}
	const checked = (wrapper: VueWrapper<any>) =>
		wrapper
			.findAll('input[type="radio"]')
			.map((input) => (input.element as HTMLInputElement).checked)

	it('leaves the target question blank and restores the last answer on return', async () => {
		resourceState.response = choicesQuizResponse(2)
		const wrapper = mountQuiz()
		await flushPromises()
		await startQuiz(wrapper)

		await goTo(wrapper, '2')
		await wrapper.findAll('input[type="radio"]')[1].trigger('change')
		await goTo(wrapper, 'Previous')

		expect(wrapper.text()).toContain('Question body 1')
		expect(checked(wrapper)).toEqual([false, false])

		await goTo(wrapper, '2')
		expect(checked(wrapper)).toEqual([false, true])
		wrapper.unmount()
	})

	// Question 2 is never opened: a blank text answer is saved on leaving a
	// question, and reloading that would hide the leak.
	it('does the same for a text answer on a question not opened yet', async () => {
		const response = choicesQuizResponse(3)
		Object.values(response.questions_by_name).forEach(
			(question) => (question.type = 'User Input'),
		)
		resourceState.response = response
		const wrapper = mountQuiz()
		await flushPromises()
		await startQuiz(wrapper)
		const answer = () =>
			(wrapper.get('textarea').element as HTMLTextAreaElement).value

		await goTo(wrapper, '3')
		await wrapper.get('textarea').setValue('Last answer')
		await goTo(wrapper, 'Previous')

		expect(wrapper.text()).toContain('Question body 2')
		expect(answer()).toBe('')

		await goTo(wrapper, '3')
		expect(answer()).toBe('Last answer')
		wrapper.unmount()
	})

	it('keeps the answer and marks it answered when its own step is clicked', async () => {
		resourceState.response = choicesQuizResponse(2)
		const wrapper = mountQuiz()
		await flushPromises()
		await startQuiz(wrapper)

		await wrapper.findAll('input[type="radio"]')[1].trigger('change')
		await goTo(wrapper, '1')

		expect(checked(wrapper)).toEqual([false, true])
		const step = wrapper.find('nav').findAll('button')[0]
		expect(step.attributes('aria-label')).toBe('Question 1, answered')
		wrapper.unmount()
	})
})

// Guards the quiz card's skeleton, header summary, option rows and verdict.
// Came with this branch's restyle of the quiz block as an assessment card.
// Added on feat/assessment-visual-redesign to pin the new card's states.
describe('Quiz card', () => {
	it('shows a skeleton card until the quiz lands', async () => {
		const wrapper = mountQuiz()
		expect(wrapper.find('[data-testid="quiz-skeleton"]').exists()).toBe(true)

		await flushPromises()
		expect(wrapper.find('[data-testid="quiz-skeleton"]').exists()).toBe(false)
		expect(wrapper.text()).toContain('Start Quiz')
	})

	// The stats repeat it before the start, so the header carries it only during
	// the attempt.
	it('summarises the quiz type, size and pass mark in the header once started', async () => {
		resourceState.response = choicesQuizResponse(2)
		const wrapper = mountQuiz()
		await flushPromises()
		const summary =
			'Multiple choice\u2002·\u20022 questions\u2002·\u2002pass at 70%'
		expect(wrapper.text()).not.toContain(summary)

		await startQuiz(wrapper)

		expect(wrapper.text()).toContain(summary)
	})

	it('renders one option row per option and a verdict after Check', async () => {
		const response = choicesQuizResponse(1)
		response.quiz.show_answers = 1
		resourceState.response = response
		resourceState.checkAnswer = [1, 0]
		const wrapper = mountQuiz()
		await flushPromises()
		await startQuiz(wrapper)

		expect(wrapper.text()).toContain('Question 1 of 1')
		const options = wrapper.findAll('input[type="radio"]')
		expect(options).toHaveLength(2)
		expect(wrapper.find('[data-testid="quiz-feedback"]').exists()).toBe(false)

		await options[0].trigger('change')
		const check = wrapper
			.findAll('button')
			.find((button) => button.text() === 'Check')
		await check!.trigger('click')
		await flushPromises()

		const feedback = wrapper.find('[data-testid="quiz-feedback"]')
		expect(feedback.exists()).toBe(true)
		expect(feedback.text()).toBe('Correct')
		const firstOption = wrapper.findAll('label')[0]
		expect(firstOption.classes()).toContain('bg-surface-green-1')
	})
})

describe('Quiz for screen readers', () => {
	// Guards: answers not named by the question, verdicts and steps told by icon
	// colour, feedback unannounced, unnamed progress, focus lost at the summary.
	// Introduced in #713, #1062, #2713 and #2823; test added with the a11y audit remediation.
	const result = {
		is_open_ended: 0,
		percentage: 100,
		score: 1,
		score_out_of: 1,
	}

	const start = async (count = 1, question = {}, quiz = {}) => {
		const response = choicesQuizResponse(count)
		Object.assign(response.quiz, quiz)
		Object.assign(response.questions_by_name.Q1, question)
		resourceState.response = response
		const wrapper = mount(Quiz, {
			props: { quizName: 'QUIZ-1' },
			attachTo: document.body,
			global: {
				provide: { $user: { data: { name: 'learner@example.com' } } },
				mocks: { __: (s: string) => globalThis.__(s) },
			},
		})
		await flushPromises()
		await startQuiz(wrapper)
		return wrapper
	}

	const pick = async (wrapper: VueWrapper<any>, button: string) => {
		await wrapper.findAll('input[type="radio"]')[0].trigger('change')
		await wrapper
			.findAll('button')
			.find((b) => b.text() === button)!
			.trigger('click')
		await flushPromises()
	}

	beforeEach(() => {
		document.body.innerHTML = ''
	})

	it.each([
		[{}, '[role="radiogroup"]'],
		[{ multiple: 1 }, '[role="group"]'],
		[{ type: 'User Input' }, '[aria-labelledby]'],
	])(
		'names the %o answer control by the question',
		async (question, selector) => {
			const wrapper = await start(1, question)
			const text = wrapper
				.findAll('div')
				.find((div) => div.element.innerHTML.trim() === 'Question body 1')!
			expect(text.attributes('id')).toBeTruthy()
			expect(wrapper.get(selector).attributes('aria-labelledby')).toBe(
				text.attributes('id'),
			)
		},
	)

	it.each([
		{ verdicts: [1, 0], first: ['Your answer, correct'], second: [] },
		{
			verdicts: [0, 2],
			first: ['Your answer, incorrect'],
			second: ['Correct answer'],
		},
	])(
		'announces verdicts $verdicts in text',
		async ({ verdicts, first, second }) => {
			resourceState.checkAnswer = verdicts
			const wrapper = await start(1, {}, { show_answers: 1 })
			const status = wrapper.get('[role="status"]')
			expect(status.text()).toBe('')

			await pick(wrapper, 'Check')

			expect(wrapper.get('[role="status"]').element).toBe(status.element)
			expect(status.text()).not.toBe('')
			const srText = (i: number) =>
				wrapper
					.findAll('label')
					[i].findAll('.sr-only')
					.map((s) => s.text())
			expect([srText(0), srText(1)]).toEqual([first, second])
			const tag = wrapper
				.findAll('label')[0]
				.find('[aria-hidden="true"].text-sm.font-medium')
			expect(tag.text()).toBe('Your answer')
		},
	)

	it('names each step with its answered state and exposes named progress', async () => {
		const wrapper = await start(2)
		const nav = () => wrapper.find('nav').findAll('button')
		expect(nav()[0].attributes('aria-label')).toBe('Question 1, not answered')
		expect(nav()[0].attributes('aria-current')).toBe('step')
		expect(wrapper.get('[role="progressbar"]').attributes()).toMatchObject({
			'aria-valuenow': '1',
			'aria-valuemax': '2',
			'aria-label': 'Quiz progress',
		})

		await pick(wrapper, 'Next')

		expect(nav()[0].attributes('aria-label')).toBe('Question 1, answered')
		expect(nav()[1].attributes('aria-current')).toBe('step')
		expect(nav()[0].find('svg').attributes('aria-hidden')).toBe('true')
	})

	it('moves focus to the summary heading after a submit, not on a result alone', async () => {
		const wrapper = await start(1, {}, { show_answers: 1 })
		const submission = (wrapper.vm as any).quizSubmission
		submission.data = result
		await flushPromises()
		expect(wrapper.text()).toContain('Quiz result')
		expect(document.activeElement?.tagName).not.toBe('H2')

		submission.submit.mockImplementation((_: unknown, callbacks: any) => {
			submission.data = { ...result }
			callbacks?.onSuccess?.()
		})
		;(wrapper.vm as any).submitQuiz()
		await flushPromises()
		expect(document.activeElement?.textContent?.trim()).toBe('Quiz result')
	})
})

// Guards a confirmed submit lost to a closed tab: submitQuiz waits 500ms before
// sending, and a page gone in that window sends neither the request nor, once
// the beacon skipped any submit under way, the beacon. Added after #3176.
describe('Quiz closed while submitting', () => {
	const sendBeacon = vi.fn(() => true)
	const submitUrl = 'lms.lms.doctype.lms_quiz.lms_quiz.submit_quiz'

	const beaconReason = () => {
		const [, body] = sendBeacon.mock.calls[0] as unknown as [
			string,
			URLSearchParams,
		]
		return body.get('submission_reason')
	}

	const startAttempt = async () => {
		const wrapper = mountQuiz()
		await flushPromises()
		await startQuiz(wrapper)
		resourceState.submits.length = 0
		return wrapper
	}

	beforeEach(() => {
		resourceState.response = choicesQuizResponse(1)
		sendBeacon.mockClear()
		Object.assign(navigator, { sendBeacon })
		vi.useFakeTimers()
		return () => vi.useRealTimers()
	})

	it('submits by beacon when the page closes on an idle attempt', async () => {
		const wrapper = await startAttempt()
		window.dispatchEvent(new Event('pagehide'))

		expect(sendBeacon).toHaveBeenCalledTimes(1)
		expect(beaconReason()).toBe('browser_closed')
		wrapper.unmount()
	})

	it('hands a submit still waiting to go out to the beacon', async () => {
		const wrapper = await startAttempt()
		;(wrapper.vm as any).submitQuiz('timer_expired')
		window.dispatchEvent(new Event('pagehide'))
		await vi.advanceTimersByTimeAsync(1000)

		expect(sendBeacon).toHaveBeenCalledTimes(1)
		expect(beaconReason()).toBe('timer_expired')
		expect(resourceState.submits).not.toContain(submitUrl)
		wrapper.unmount()
	})

	it('sends no beacon once the submit request is in flight', async () => {
		const wrapper = await startAttempt()
		const submission = (wrapper.vm as any).quizSubmission
		submission.submit.mockImplementation(() => {
			submission.loading = true
		})
		;(wrapper.vm as any).submitQuiz()
		await vi.advanceTimersByTimeAsync(1000)
		window.dispatchEvent(new Event('pagehide'))

		expect(submission.submit).toHaveBeenCalledTimes(1)
		expect(sendBeacon).not.toHaveBeenCalled()
		wrapper.unmount()
	})

	it('shows Submit as loading from the moment the submit starts', async () => {
		const wrapper = await startAttempt()
		const submitButton = () =>
			wrapper.findAll('button').find((button) => button.text() === 'Submit')!
		expect(submitButton().attributes('disabled')).toBeUndefined()
		;(wrapper.vm as any).submitQuiz()
		await wrapper.vm.$nextTick()

		expect(submitButton().attributes('disabled')).toBeDefined()
		wrapper.unmount()
	})
})

describe('Quiz submission history', () => {
	const attemptReads = () =>
		resourceState.request.mock.calls.filter(
			([url, params]) =>
				url === 'frappe.client.get_list' &&
				params?.doctype === 'LMS Quiz Submission',
		)

	it('loads past attempts for a quiz with unlimited attempts that shows its history', async () => {
		resourceState.response.quiz.show_submission_history = 1
		mountQuiz()
		await flushPromises()
		expect(attemptReads()).toHaveLength(1)
	})

	it('reads no attempts when nothing needs them', async () => {
		mountQuiz()
		await flushPromises()
		expect(attemptReads()).toHaveLength(0)
	})
	it('asks for every attempt, not only the first page', async () => {
		resourceState.response.quiz.show_submission_history = 1
		mountQuiz()
		await flushPromises()
		expect(attemptReads()[0][1].limit_page_length).toBe(0)
	})
	it("aborts the old quiz's attempts request when the lesson switches quizzes", async () => {
		resourceState.response.quiz.show_submission_history = 1
		const wrapper = mountQuiz()
		await flushPromises()
		const attemptsResource = [...resourceState.resources].find(
			(resource) => resource.url === 'frappe.client.get_list',
		)
		await wrapper.setProps({ quizName: 'QUIZ-2' })
		expect(attemptsResource.abort).toHaveBeenCalled()
	})
	it('passes an open-ended quiz to the history as graded later', async () => {
		resourceState.response.quiz.show_submission_history = 1
		resourceState.response.quiz.is_open_ended = true
		resourceState.attempts = [{ name: 'A1', percentage: 0 }]
		const wrapper = mountQuiz()
		await flushPromises()
		expect(
			wrapper.findComponent({ name: 'QuizAttempts' }).props('gradedLater'),
		).toBe(true)
	})
})

describe('Quiz with a personal pick and an attempt limit', () => {
	const quizReads = () =>
		resourceState.request.mock.calls.filter(
			([url]) => url === 'lms.lms.utils.get_quiz_with_questions'
		)

	it('loads the quiz once instead of reloading it forever', async () => {
		resourceState.response.quiz.personal_pick = 1
		resourceState.response.quiz.max_attempts = 2
		mountQuiz()
		await flushPromises()
		await flushPromises()
		expect(quizReads()).toHaveLength(1)
	})
})
