// Guards the assignment card: skeleton, brief, and the per-type answer input.
// Came with this branch's assignment block restyle as an assessment card.
// Added on feat/assessment-visual-redesign to pin the card's states.
import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, reactive } from 'vue'

const state = vi.hoisted(() => ({
	assignment: null as Record<string, unknown> | null,
	loading: false,
	submission: null as {
		doc: Record<string, unknown> | null
		setValue: { submit: (...args: unknown[]) => void }
	} | null,
}))

vi.mock('frappe-ui', () => {
	const passthrough = (tag: string) =>
		defineComponent({
			inheritAttrs: true,
			setup:
				(_p, { slots }) =>
				() =>
					h(tag, slots.default?.()),
		})
	return {
		Alert: defineComponent({
			props: ['title'],
			setup: (props) => () => h('div', props.title),
		}),
		Badge: passthrough('span'),
		Button: defineComponent({
			setup:
				(_p, { slots }) =>
				() =>
					h('button', [slots.icon?.(), slots.default?.()]),
		}),
		FileUploader: defineComponent({
			setup:
				(_p, { slots }) =>
				() =>
					h(
						'div',
						slots.default?.({
							uploading: false,
							progress: 0,
							openFileSelector: () => {},
						})
					),
		}),
		FormControl: defineComponent({
			props: ['placeholder', 'modelValue', 'disabled'],
			setup: (props) => () =>
				h('input', {
					'data-testid': 'url-input',
					placeholder: props.placeholder,
					value: props.modelValue,
					disabled: props.disabled,
				}),
		}),
		Skeleton: defineComponent({ render: () => h('div') }),
		Tooltip: passthrough('div'),
		KeyboardShortcut: passthrough('span'),
		call: vi.fn(),
		toast: { error: vi.fn(), success: vi.fn() },
		createResource: () =>
			reactive({
				data: state.assignment,
				loading: state.loading,
				reload: vi.fn(),
			}),
		createDocumentResource: () => {
			const resource = reactive({
				doc: null as Record<string, unknown> | null,
				reload: vi.fn(),
				setValue: { submit: vi.fn() },
			})
			state.submission = resource
			return resource
		},
	}
})

vi.mock('@/router', () => ({
	default: {
		push: vi.fn(),
		currentRoute: { value: { name: 'Lesson', query: {} } },
	},
}))
vi.mock('@/components/RichTextEditor.vue', () => ({
	default: defineComponent({
		props: ['content', 'editable'],
		setup: (props) => () =>
			h('div', {
				'data-testid': 'text-answer',
				'data-editable': String(props.editable),
				innerHTML: props.content,
			}),
	}),
}))
vi.mock('@/utils', () => ({ validateFile: vi.fn() }))

import Assignment from '@/components/Assignment.vue'

const translate = (message: string) => {
	if (!/{\d+}/.test(message)) return message
	return {
		format: (...args: unknown[]) =>
			message.replace(/{(\d+)}/g, (_m, i) => String(args[Number(i)])),
	}
}

const learner = { name: 'learner@example.com' }
const evaluator = { name: 'evaluator@example.com', is_evaluator: true }

const mountAssignment = async (
	user: Record<string, unknown> = learner,
	submission?: Record<string, unknown>
) => {
	const wrapper = mount(Assignment, {
		props: {
			assignmentID: 'ASG-1',
			showTitle: false,
			submissionName: submission ? 'SUB-1' : 'new',
		},
		global: {
			provide: { $user: { data: user } },
			mocks: { __: translate },
		},
	})
	if (submission && state.submission) state.submission.doc = submission
	await flushPromises()
	return wrapper
}

const ended = {
	enable_scheduling: 1,
	schedule_end: '2020-01-01T00:00:00Z',
}

const learnerSubmission = (fields: Record<string, unknown>) => ({
	name: 'SUB-1',
	owner: learner.name,
	status: 'Not Graded',
	...fields,
})

beforeEach(() => {
	state.assignment = null
	state.loading = false
	state.submission = null
})

describe('the assignment card', () => {
	it('renders only the URL input for a URL assignment', async () => {
		state.assignment = {
			title: 'Portfolio',
			type: 'URL',
			question: '<p>Link your repo.</p>',
		}
		const wrapper = await mountAssignment()

		expect(wrapper.find('[data-testid="url-input"]').exists()).toBe(true)
		expect(wrapper.find('[data-testid="assignment-dropzone"]').exists()).toBe(
			false
		)
	})

	it("shows an evaluator the learner's attachment, without upload or remove", async () => {
		state.assignment = { title: 'Report', type: 'PDF', question: '<p>Q</p>' }
		const wrapper = await mountAssignment(
			evaluator,
			learnerSubmission({ assignment_attachment: '/private/files/report.pdf' })
		)

		const file = wrapper.get('[data-testid="assignment-attachment"]')
		expect(file.text()).toContain('report.pdf')
		expect(file.find('button').exists()).toBe(false)
		expect(wrapper.find('[data-testid="assignment-dropzone"]').exists()).toBe(
			false
		)
	})

	it("lets an evaluator listen to a learner's audio answer", async () => {
		state.assignment = { title: 'Pitch', type: 'Audio', question: '<p>Q</p>' }
		const wrapper = await mountAssignment(
			evaluator,
			learnerSubmission({ assignment_attachment: '/private/files/pitch.m4a' })
		)

		expect(
			wrapper.get('[data-testid="assignment-attachment"]').text()
		).toContain('pitch.m4a')
		const player = wrapper.get('[data-testid="assignment-audio"]')
		expect(player.find('source').attributes('type')).toBe('audio/mp4')
	})

	it('shows an evaluator no empty drop zone when nothing was attached', async () => {
		state.assignment = { title: 'Report', type: 'PDF', question: '<p>Q</p>' }
		const wrapper = await mountAssignment(evaluator, learnerSubmission({}))

		expect(wrapper.find('[data-testid="assignment-attachment"]').exists()).toBe(
			false
		)
		expect(wrapper.find('[data-testid="assignment-dropzone"]').exists()).toBe(
			false
		)
	})

	it('still shows the URL answer read-only after the schedule ended', async () => {
		state.assignment = {
			title: 'Portfolio',
			type: 'URL',
			question: '<p>Q</p>',
			...ended,
		}
		const wrapper = await mountAssignment(
			evaluator,
			learnerSubmission({ answer: 'https://example.com/repo' })
		)

		const input = wrapper.get('[data-testid="url-input"]')
		expect((input.element as HTMLInputElement).value).toBe(
			'https://example.com/repo'
		)
		expect(input.attributes('disabled')).toBeDefined()
	})

	it('still shows the text answer read-only after the schedule ended', async () => {
		state.assignment = {
			title: 'Essay',
			type: 'Text',
			question: '<p>Q</p>',
			...ended,
		}
		const wrapper = await mountAssignment(
			evaluator,
			learnerSubmission({ answer: '<p>My essay</p>' })
		)

		const answer = wrapper.get('[data-testid="text-answer"]')
		expect(answer.text()).toBe('My essay')
		expect(answer.attributes('data-editable')).toBe('false')
	})

	it('shows only the schedule message to a learner with no submission', async () => {
		state.assignment = {
			title: 'Portfolio',
			type: 'URL',
			question: '<p>Q</p>',
			...ended,
		}
		const wrapper = await mountAssignment()

		expect(wrapper.text()).toContain(
			'The schedule for this assignment has ended.'
		)
		expect(wrapper.find('[data-testid="url-input"]').exists()).toBe(false)
	})
})

describe('grading a submission', () => {
	it('is offered on others, and on their own where the server allows it', async () => {
		state.assignment = { title: 'Essay', type: 'Text', question: '<p>Q</p>' }
		const others = await mountAssignment(
			evaluator,
			learnerSubmission({ member: learner.name })
		)
		expect(others.text()).toContain('Grading')

		const own = await mountAssignment(
			evaluator,
			learnerSubmission({ owner: evaluator.name, member: evaluator.name })
		)
		expect(own.text()).not.toContain('Grading')

		state.assignment = { ...state.assignment, can_grade_own: true }
		const allowed = await mountAssignment(
			learner,
			learnerSubmission({ member: learner.name })
		)
		expect(allowed.text()).toContain('Grading')
	})

	const gradeWithSavedComments = async () => {
		state.assignment = { title: 'Report', type: 'PDF', question: '<p>Q</p>' }
		const wrapper = await mountAssignment(
			evaluator,
			learnerSubmission({ comments: '<p>Saved</p>' })
		)
		const comments = wrapper.findComponent('[data-testid="text-answer"]')
		comments.vm.$emit('change', '<p>Draft</p>')
		await flushPromises()
		return { wrapper, comments }
	}

	it('keeps unsaved comments when the grade changes, and saves both', async () => {
		const { wrapper, comments } = await gradeWithSavedComments()

		// What the grade select's v-model does.
		state.submission!.doc!.status = 'Pass'
		await flushPromises()

		expect(comments.text()).toBe('Draft')
		const save = wrapper.findAll('button').find((b) => b.text() == 'Save')!
		await save.trigger('click')
		expect(state.submission!.setValue.submit).toHaveBeenCalledWith(
			expect.objectContaining({ status: 'Pass', comments: '<p>Draft</p>' }),
			expect.anything()
		)
	})

	it('still shows the comments of a doc freshly loaded from the server', async () => {
		const { comments } = await gradeWithSavedComments()

		state.submission!.doc = learnerSubmission({ comments: '<p>Reloaded</p>' })
		await flushPromises()

		expect(comments.text()).toBe('Reloaded')
	})
})
