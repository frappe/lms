// Plain JS: the SFCs and modules under test have no type declarations.
import { describe, expect, it, vi } from 'vitest'
import { defineComponent, ref } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { getQuestion, createQuestion } from '@/composables/useQuestionDoc'
import QuestionBankPanel from '@/components/Quiz/QuestionBankPanel.vue'
import Quizzes from '@/pages/Quizzes.vue'
import QuizForm from '@/pages/Forms/QuizForm.vue'
import QuizSubmission from '@/pages/QuizSubmission.vue'
import { installFrappe, message, methodOf } from './helpers/frappe'

vi.mock('vue-router', async (importOriginal) => ({
	...(await importOriginal()),
	useRouter: () => ({ push: vi.fn(), currentRoute: ref({ query: {} }) }),
	onBeforeRouteLeave: vi.fn(),
}))
vi.mock('@framework/ui/composables/useUserRoles', () => ({
	useUserRoles: () => ({ roles: { value: null } }),
}))
vi.mock('@/stores/session', () => ({ sessionStore: () => ({ brand: {} }) }))

const BANK = 'lms.lms.quizzes.questions.get_question_bank'

describe('a bank question', () => {
	it('loads through a POST and resolves the document', async () => {
		const { requests } = installFrappe(() => message({ name: 'Q-1' }))
		await expect(getQuestion('Q-1')).resolves.toEqual({ name: 'Q-1' })
		expect(requests[0].method).toBe('POST')
		expect(methodOf(requests[0])).toBe('frappe.client.get')
		expect(JSON.parse(requests[0].data)).toEqual({
			doctype: 'LMS Question',
			name: 'Q-1',
		})
	})

	it('rejects a failed save with the server message', async () => {
		installFrappe(() => ({
			status: 417,
			data: { message: 'Pick an answer' },
		}))
		await expect(createQuestion({ question: 'x' })).rejects.toMatchObject({
			messages: ['Pick an answer'],
		})
	})
})

describe('the question bank', () => {
	it('fetches once on open and again after a search settles', async () => {
		vi.useFakeTimers()
		const { requests } = installFrappe((req) =>
			methodOf(req) === BANK
				? message([{ name: 'Q-1', question: 'One', type: 'Choices' }])
				: undefined
		)
		const wrapper = mount(QuestionBankPanel, {
			props: { quizName: 'QZ-1', inQuizQuestionNames: ['Q-0'] },
			global: { stubs: { ResponsiveListView: true, Dropdown: true } },
		})
		await flushPromises()
		wrapper.setProps({ inQuizQuestionNames: ['Q-0', 'Q-2'] })
		await flushPromises()
		await wrapper.find('input').setValue('two')
		await vi.advanceTimersByTimeAsync(300)
		await flushPromises()
		vi.useRealTimers()

		const bank = requests.filter((req) => methodOf(req) === BANK)
		expect(bank.map((req) => req.method)).toEqual(['POST', 'POST'])
		expect(JSON.parse(bank[1].data)).toMatchObject({
			quiz: 'QZ-1',
			search: 'two',
			exclude: ['Q-0', 'Q-2'],
		})
	})
})

// Questions, Quizzes, Assignments and Quiz Submissions page the same way.
describe('an assessment list', () => {
	it('loads more by growing the limit, and starts over on a new page size', async () => {
		const { requests } = installFrappe((req) =>
			req.url.includes('/api/resource/')
				? {
						data: {
							data: Array.from(
								{ length: req.params.limit },
								(_, index) => ({
									name: `QZ-${index}`,
									modified: '2026-01-01',
								})
							),
						},
				  }
				: req.url.endsWith('/count')
				? { data: { data: 99 } }
				: undefined
		)
		const ListPage = defineComponent({
			name: 'ListPage',
			props: ['rows', 'hasNextPage', 'totalCount', 'pageLength'],
			emits: ['load-more', 'update:pageLength'],
			template: '<div />',
		})
		const wrapper = mount(Quizzes, {
			global: {
				provide: {
					$user: { data: { is_moderator: true } },
					$dayjs: () => ({ format: () => '01 Jan 2026' }),
				},
				stubs: { ListPage },
			},
		})
		await flushPromises()
		const page = wrapper.findComponent(ListPage)
		page.vm.$emit('load-more')
		await flushPromises()
		page.vm.$emit('update:pageLength', 60)
		await flushPromises()

		const lists = requests.filter((req) =>
			req.url.includes('/api/resource/')
		)
		expect(lists.map((req) => req.method)).toEqual(['GET', 'GET', 'GET'])
		expect(lists.map((req) => req.params.limit)).toEqual([24, 48, 60])
		expect(lists[0]).toMatchObject({
			url: '/api/resource/LMS Quiz',
			params: { order_by: 'modified desc', filters: '{}' },
		})
		expect(page.props('rows')).toHaveLength(60)
		expect(page.props('hasNextPage')).toBe(true)
		expect(page.props('totalCount')).toBe(99)
	})
})

const QUIZ = {
	name: 'QZ-1',
	title: 'Basics',
	total_marks: 1,
	questions: [{ name: 'row-1', question: 'Q-1', marks: 1 }],
}
const GRADE =
	'lms.lms.doctype.lms_quiz_submission.lms_quiz_submission.grade_quiz_submission'

describe('the quiz form', () => {
	const mountForm = (respond) => {
		const { requests } = installFrappe((req) => {
			if (req.url === '/api/resource/LMS Quiz/QZ-1')
				return { data: { data: QUIZ } }
			if (methodOf(req) === 'frappe.client.has_permission')
				return message({ has_permission: true })
			return respond?.(req) ?? message({})
		})
		const wrapper = mount(QuizForm, {
			props: { quizID: 'QZ-1' },
			shallow: true,
			global: {
				provide: { $user: { data: { is_moderator: true } } },
				stubs: { RouterLink: true },
			},
		})
		return { requests, vm: wrapper.vm }
	}

	it('loads the quiz and saves it through set_value', async () => {
		const { requests, vm } = mountForm((req) =>
			methodOf(req) === 'frappe.client.set_value'
				? message({ ...QUIZ, title: 'Saved' })
				: undefined
		)
		await flushPromises()
		vm.quizDetails.doc.title = 'Renamed'
		await vm.submitQuiz({ notify: false })

		const save = requests.find(
			(req) => methodOf(req) === 'frappe.client.set_value'
		)
		expect(save.method).toBe('POST')
		expect(JSON.parse(save.data)).toMatchObject({
			doctype: 'LMS Quiz',
			name: 'QZ-1',
			fieldname: {
				title: 'Renamed',
				questions: [{ question: 'Q-1', idx: 1 }],
			},
		})
		expect(vm.quizDetails.doc.title).toBe('Saved')
		expect(vm.quizDetails.isDirty).toBe(false)
	})

	it('keeps the edit and stays dirty when the server refuses it', async () => {
		const { vm } = mountForm((req) =>
			methodOf(req) === 'frappe.client.set_value'
				? { status: 417, data: { message: 'Title taken' } }
				: undefined
		)
		await flushPromises()
		vm.quizDetails.doc.title = 'Renamed'
		await expect(vm.submitQuiz({ notify: false })).resolves.toBe(false)
		expect(vm.quizDetails.doc.title).toBe('Renamed')
		expect(vm.quizDetails.isDirty).toBe(true)
	})
})

describe('a quiz submission', () => {
	it('grades through the grading method and takes the saved doc', async () => {
		const doc = {
			name: 'QS-1',
			result: [{ name: 'r1', question_type: 'Open Ended', marks: 0 }],
		}
		const { requests } = installFrappe((req) => {
			if (req.url === '/api/resource/LMS Quiz Submission/QS-1')
				return { data: { data: doc } }
			if (methodOf(req) === GRADE)
				return message({
					...doc,
					result: [{ ...doc.result[0], marks: 2 }],
				})
			return message([])
		})
		const wrapper = mount(QuizSubmission, {
			props: { submission: 'QS-1' },
			shallow: true,
			global: { provide: { $user: { data: { is_evaluator: true } } } },
		})
		await flushPromises()
		const vm = wrapper.vm
		vm.submissionDetails.doc.result[0].marks = '2'
		vm.saveSubmission()
		await flushPromises()

		const grade = requests.find((req) => methodOf(req) === GRADE)
		expect(grade.method).toBe('POST')
		expect(JSON.parse(grade.data)).toEqual({
			submission: 'QS-1',
			marks: { r1: 2 },
		})
		expect(vm.submissionDetails.isDirty).toBe(false)
		expect(
			requests.some(
				(req) =>
					methodOf(req) ===
					'lms.lms.quizzes.violations.get_quiz_violation_logs'
			)
		).toBe(true)
	})
})
