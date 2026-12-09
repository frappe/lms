import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import Quiz from '@/components/Quiz.vue'
import QuizBlock from '@/components/QuizBlock.vue'
import {
	currentFullscreenElement,
	FULLSCREEN_EXIT_GRACE_MS,
	isFullscreenSupported,
} from '@/utils/proctoring'

const resourceState = vi.hoisted(() => ({
	cache: new Map<string, any>(),
	response: null as any,
	submissionError: null as any,
	submits: [] as Array<{ url: string; params: any }>,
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
			if (options.url === 'lms.lms.utils.get_quiz_with_questions') {
				await Promise.resolve()
				const raw = structuredClone(resourceState.response)
				const transformed = options.transform?.(raw)
				resource.data = transformed == null ? raw : transformed
				options.onSuccess?.(raw)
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
			submit: vi.fn(async (params: unknown, submitOptions?: any) => {
				resourceState.submits.push({ url: options.url, params })
				if (options.url === 'lms.lms.doctype.lms_quiz.lms_quiz.submit_quiz') {
					if (resourceState.submissionError) {
						submitOptions?.onError?.(resourceState.submissionError)
					} else {
						resource.data = { submission: 'SUB-1', percentage: 100 }
						submitOptions?.onSuccess?.(resource.data)
					}
				}
			}),
			reset: vi.fn(() => {
				resource.data = null
			}),
		})

		if (key) resourceState.cache.set(key, resource)
		if (options.auto) void reload()
		return resource
	}

	const empty = { template: '<div><slot /></div>' }

	return {
		createResource,
		call: vi.fn(),
		toast: { warning: vi.fn(), error: vi.fn(), success: vi.fn() },
		Alert: {
			props: ['title', 'theme'],
			template: '<div class="alert"><div v-if="title">{{ title }}</div><slot /></div>',
		},
		Button: {
			props: {
				disabled: { type: Boolean, default: false },
				loading: { type: Boolean, default: false },
			},
			emits: ['click'],
			template:
				'<button type="button" :disabled="disabled" @click="$emit(\'click\')"><slot /></button>',
		},
		Badge: empty,
		Checkbox: {
			props: ['modelValue'],
			template: '<div><slot name="label" /><slot /></div>',
		},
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
			props: ['open', 'title', 'actions'],
			template:
				'<div v-if="open" data-testid="dialog"><h4>{{ title }}</h4><slot /><button v-for="a in (actions || [])" :key="a.label" type="button" @click="a.onClick()">{{ a.label }}</button></div>',
		},
		FormControl: empty,
		LoadingIndicator: empty,
		Progress: empty,
		Skeleton: empty,
	}
})

vi.mock('frappe-ui/experimental', () => ({
	ListView: { template: '<div><slot /></div>' },
}))

vi.mock('@/components/ProgressBar.vue', () => ({
	default: { template: '<div />' },
}))

vi.mock('@/components/ProctoringMonitor.vue', () => ({
	default: {
		props: ['active', 'maxViolations', 'violationCount', 'allowStart'],
		emits: ['camera-ready', 'violation'],
		mounted() {
			this.$emit('camera-ready', true)
		},
		template: '<div data-testid="proctoring-monitor" />',
	},
}))

vi.mock('@/utils/sanitizeRichHTML', () => ({
	sanitizeRichHTML: (value: string) => value,
}))

vi.mock('@/utils/format', () => ({
	timeAgo: (value: string) => value,
}))

vi.stubGlobal('__', (value: string) => value)

String.prototype.format = function (...args: unknown[]) {
	return this.replace(/\{(\d+)\}/g, (_match: string, index: number) =>
		String(args[index])
	)
}

const makeQuizResponse = (overrides: Record<string, unknown> = {}) => ({
	quiz: {
		name: 'QUIZ-ZEN-1',
		title: 'Zen Fullscreen Quiz',
		duration: 0,
		passing_percentage: 70,
		shuffle_questions: 0,
		show_answers: 0,
		show_submission_history: 0,
		enforce_fullscreen: 1,
		enable_proctoring: 0,
		max_violations: 3,
		questions: [{ question: 'Q1', marks: 1 }],
		...overrides,
	},
	questions_by_name: {
		Q1: {
			name: 'Q1',
			question: 'What is Zen Mode?',
			type: 'Choices',
			multiple: 0,
			option_1: 'Container fullscreen',
			is_correct_1: 1,
		},
	},
})

let fsElement: Element | null = null
let fsEnabled = true
let mountCounter = 0

function setFullscreenElement(el: Element | null) {
	fsElement = el
	document.dispatchEvent(new Event('fullscreenchange'))
}

function installFullscreenMocks(requestImpl?: (this: Element) => Promise<void>) {
	Object.defineProperty(document, 'fullscreenEnabled', {
		configurable: true,
		get: () => fsEnabled,
	})
	Object.defineProperty(document, 'fullscreenElement', {
		configurable: true,
		get: () => fsElement,
	})
	Object.defineProperty(document, 'webkitIsFullScreen', {
		configurable: true,
		get: () => Boolean(fsElement),
	})
	;(document as any).exitFullscreen = vi.fn(async () => {
		setFullscreenElement(null)
	})
	HTMLElement.prototype.requestFullscreen =
		requestImpl ??
		vi.fn(async function (this: Element) {
			setFullscreenElement(this)
		})
}

// A mounted quiz listens for fullscreenchange on the document. One left alive by an
// earlier test locks itself on the next exit too and takes the focus.
const mounted: Array<{ unmount: () => void }> = []
const track = <T extends { unmount: () => void }>(wrapper: T): T => {
	mounted.push(wrapper)
	return wrapper
}

const mountQuiz = (props: Record<string, unknown> = {}) =>
	track(
		mount(Quiz, {
			props: { quizName: 'QUIZ-ZEN-1', ...props },
			attachTo: document.body,
			global: {
				config: { idPrefix: `zen-quiz-${++mountCounter}` },
				provide: { $user: { data: { name: 'learner@example.com' } } },
				mocks: { __: (value: string) => value },
			},
		})
	)

describe('Quiz Zen Mode Full-Screen Enforcement', () => {
	beforeEach(() => {
		vi.useFakeTimers()
		fsElement = null
		fsEnabled = true
		resourceState.cache.clear()
		resourceState.submits.length = 0
		resourceState.submissionError = null
		resourceState.response = makeQuizResponse()
		localStorage.clear()
		installFullscreenMocks()
	})

	afterEach(() => {
		mounted.splice(0).forEach((wrapper) => wrapper.unmount())
		vi.useRealTimers()
		vi.restoreAllMocks()
		document.body.innerHTML = ''
	})

	it('reports full-screen support and active element helpers accurately', () => {
		expect(isFullscreenSupported()).toBe(true)
		expect(currentFullscreenElement()).toBeNull()

		fsEnabled = false
		expect(isFullscreenSupported()).toBe(false)
	})

	it('blocks quiz start and warns learner when browser does not support full-screen', async () => {
		fsEnabled = false
		const wrapper = mountQuiz()
		await flushPromises()

		expect(
			wrapper.find('[data-testid="fullscreen-unsupported-alert"]').exists()
		).toBe(true)

		const startBtn = wrapper
			.findAll('button')
			.find((b) => b.text() === 'Start Quiz')
		expect(startBtn?.attributes('disabled')).toBeDefined()

		await (wrapper.vm as any).startQuiz()
		expect((wrapper.vm as any).activeQuestion).toBe(0)
	})

	it('keeps attempt unstarted and shows error alert when requestFullscreen rejects', async () => {
		vi.spyOn(console, 'warn').mockImplementation(() => {})
		installFullscreenMocks(
			vi.fn().mockRejectedValue(new Error('NotAllowedError'))
		)
		const wrapper = mountQuiz()
		await flushPromises()

		const startBtn = wrapper
			.findAll('button')
			.find((b) => b.text() === 'Start Quiz')
		await startBtn!.trigger('click')
		await flushPromises()

		expect((wrapper.vm as any).activeQuestion).toBe(0)
		expect(
			wrapper.find('[data-testid="fullscreen-entry-error-alert"]').exists()
		).toBe(true)
	})

	it('targets quizContainer for fullscreen and teleports overlays inside it', async () => {
		const wrapper = mountQuiz()
		await flushPromises()

		const container = wrapper.find('[data-testid="quiz-fullscreen-container"]')
		expect(container.exists()).toBe(true)

		const startBtn = wrapper
			.findAll('button')
			.find((b) => b.text() === 'Start Quiz')
		await startBtn!.trigger('click')
		await flushPromises()

		expect((wrapper.vm as any).activeQuestion).toBe(1)
		expect(fsElement).toBe(container.element)
		expect((wrapper.vm as any).fullscreenTeleportTarget).toBe(container.element)
	})

	it('locks quiz on full-screen exit and logs fullscreen_exit after grace period', async () => {
		resourceState.response = makeQuizResponse({
			enable_proctoring: 1,
			enforce_fullscreen: 1,
		})
		const wrapper = mountQuiz()
		await flushPromises()

		const startBtn = wrapper
			.findAll('button')
			.find((b) => b.text() === 'Start Quiz')
		await startBtn!.trigger('click')
		await flushPromises()

		expect((wrapper.vm as any).activeQuestion).toBe(1)

		// Exit full-screen mid-quiz
		setFullscreenElement(null)
		await flushPromises()

		const modal = document.body.querySelector(
			'[data-testid="fullscreen-warning-modal"]'
		)
		expect(modal).not.toBeNull()
		expect(modal?.textContent).toContain('Full-screen mode required')
		expect(modal?.textContent).toContain('Return to full screen')
		expect(modal?.textContent).toContain('Submit and leave')

		const contentWrapper = wrapper.find('[data-testid="quiz-content-wrapper"]')
		expect(contentWrapper.attributes('inert')).toBeDefined()
		expect(modal?.contains(document.activeElement)).toBe(true)
		expect(document.activeElement?.textContent?.trim()).toBe(
			'Return to full screen'
		)

		vi.advanceTimersByTime(FULLSCREEN_EXIT_GRACE_MS + 100)
		await flushPromises()

		expect((wrapper.vm as any).violationCount).toBe(1)
		expect((wrapper.vm as any).violationLog[0].eventType).toBe(
			'fullscreen_exit'
		)
	})

	it('confirms "Submit and leave" and actually submits the quiz without getting stuck', async () => {
		const wrapper = mountQuiz()
		await flushPromises()

		const startBtn = wrapper
			.findAll('button')
			.find((b) => b.text() === 'Start Quiz')
		await startBtn!.trigger('click')
		await flushPromises()

		// Exit full-screen to show warning modal
		setFullscreenElement(null)
		await flushPromises()

		const leaveBtn = Array.from(document.body.querySelectorAll('button')).find(
			(b) => b.textContent?.trim() === 'Submit and leave'
		)
		expect(leaveBtn).toBeTruthy()
		leaveBtn!.click()
		await flushPromises()

		// Confirmation dialog appears
		const dialog = document.body.querySelector('[data-testid="dialog"]')
		expect(dialog).not.toBeNull()
		expect(dialog?.textContent).toContain('Submit and leave quiz?')

		const confirmBtn = Array.from(dialog!.querySelectorAll('button')).find(
			(b) => b.textContent?.trim() === 'Submit and leave'
		)
		confirmBtn!.click()
		await flushPromises()

		// Advance past the 500ms debounce in submitQuiz()
		vi.advanceTimersByTime(600)
		await flushPromises()

		const submitCalls = resourceState.submits.filter(
			(s) => s.url === 'lms.lms.doctype.lms_quiz.lms_quiz.submit_quiz'
		)
		expect(submitCalls.length).toBe(1)
		expect(submitCalls[0].params.submission_reason).toBe('manual')
	})

	it('restores the full-screen lock when submission fails', async () => {
		resourceState.submissionError = { message: 'Network error' }
		const wrapper = mountQuiz()
		await flushPromises()

		const startBtn = wrapper
			.findAll('button')
			.find((b) => b.text() === 'Start Quiz')
		await startBtn!.trigger('click')
		await flushPromises()

		// Submit directly; submitQuiz exits fullscreen first, then server fails
		;(wrapper.vm as any).submitQuiz('manual')
		vi.advanceTimersByTime(600)
		await flushPromises()

		expect((wrapper.vm as any).isSubmitting).toBe(false)
		expect((wrapper.vm as any).showFullscreenWarning).toBe(true)
	})

	it('exempts QuizBlock lesson quizzes and does not exit a parent Lesson Zen Mode', async () => {
		const lessonContainer = document.createElement('div')
		document.body.appendChild(lessonContainer)
		setFullscreenElement(lessonContainer)

		const wrapper = track(
			mount(QuizBlock, {
				props: { quiz: 'QUIZ-ZEN-1' },
				attachTo: document.body,
				global: {
					config: { idPrefix: `zen-block-${++mountCounter}` },
					provide: { $user: { data: { name: 'learner@example.com' } } },
					mocks: { __: (value: string) => value },
				},
			})
		)
		await flushPromises()

		const quizComp = wrapper.findComponent(Quiz)
		expect(quizComp.props('isEmbeddedInLesson')).toBe(true)
		expect((quizComp.vm as any).isFullscreenEnforced).toBe(false)

		const startBtn = wrapper
			.findAll('button')
			.find((b) => b.text() === 'Start Quiz')
		await startBtn!.trigger('click')
		await flushPromises()

		// Still in lessonContainer fullscreen, not quizContainer
		expect(fsElement).toBe(lessonContainer)

		// Submitting inline quiz does not exit parent Lesson Zen Mode
		;(quizComp.vm as any).submitQuiz('manual')
		vi.advanceTimersByTime(600)
		await flushPromises()

		expect((document as any).exitFullscreen).not.toHaveBeenCalled()
		expect(fsElement).toBe(lessonContainer)
	})

	it('does not enforce full-screen for proctored quizzes unless enforce_fullscreen is toggled', async () => {
		resourceState.response = makeQuizResponse({
			enable_proctoring: 1,
			enforce_fullscreen: 0,
		})
		const wrapper = mountQuiz()
		await flushPromises()

		expect((wrapper.vm as any).isFullscreenEnforced).toBe(false)

		const startBtn = wrapper
			.findAll('button')
			.find((b) => b.text() === 'Start Quiz')
		await startBtn!.trigger('click')
		await flushPromises()

		expect((wrapper.vm as any).activeQuestion).toBe(1)
		expect(fsElement).toBeNull()
	})
})
