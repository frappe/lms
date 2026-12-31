// Plain JS: the SFCs and modules under test have no type declarations.
import { describe, expect, it, vi } from 'vitest'
import { defineComponent, effectScope, ref } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { getQuestion, createQuestion } from '@/composables/useQuestionDoc'
import QuestionBankPanel from '@/components/Quiz/QuestionBankPanel.vue'
import Quizzes from '@/pages/Quizzes.vue'
import QuizForm from '@/pages/Forms/QuizForm.vue'
import QuizSubmission from '@/pages/QuizSubmission.vue'
import Assignment from '@/components/Assignment.vue'
import AssignmentForm from '@/pages/Forms/AssignmentForm.vue'
import ProgrammingExercises from '@/pages/ProgrammingExercises/ProgrammingExercises.vue'
import ProgrammingExerciseForm from '@/pages/Forms/ProgrammingExerciseForm.vue'
import ProgrammingExerciseSubmission from '@/pages/ProgrammingExercises/ProgrammingExerciseSubmission.vue'
import ProgrammingExerciseSubmissions from '@/pages/ProgrammingExercises/ProgrammingExerciseSubmissions.vue'
import { messageOf } from '@/pages/ProgrammingExercises/exerciseRunFlow'
import AssessmentShare from '@/components/Assessment/AssessmentShare.vue'
import AssessmentBlockPreview from '@/components/Assessment/AssessmentBlockPreview.vue'
import AssessmentForm from '@/pages/Forms/AssessmentForm.vue'
import { useAssessmentAuthors } from '@/composables/useAssessmentAuthors'
import SubmissionsPage from '@/components/Submissions/SubmissionsPage.vue'
import { installFrappe, message, methodOf } from './helpers/frappe'
import { FrappeVue, resetPermissions } from '@/data'

vi.mock('vue-router', async (importOriginal) => ({
	...(await importOriginal()),
	useRouter: () => ({ push: vi.fn(), currentRoute: ref({ query: {} }) }),
	useRoute: () => ({ hash: '' }),
	onBeforeRouteLeave: vi.fn(),
}))
const { held } = vi.hoisted(() => ({ held: { roles: null } }))
vi.mock('@/stores/user', () => ({
	usersStore: () => ({ userResource: { data: held } }),
}))
vi.mock('@/composables/useFormRoute', () => ({
	useFormRoute: () => ({ close: vi.fn(), saveAndReplace: vi.fn() }),
}))
vi.mock('@/stores/settings', () => ({
	useSettings: () => ({ settings: { data: {} } }),
}))
vi.mock('@/pages/ProgrammingExercises/liveCode', () => ({
	loadLiveCode: () => Promise.resolve(),
	runLiveCode: vi.fn(),
}))
vi.mock('@/stores/session', () => ({ sessionStore: () => ({ brand: {} }) }))

// Mounted with the plugin, as main.js does, so reads share the SDK's cache.
let frappe
const install = (respond) => {
	const installed = installFrappe(respond)
	frappe = installed.frappe
	return installed
}
const mountSdk = (component, options = {}) =>
	mount(component, {
		...options,
		global: { ...options.global, plugins: [[FrappeVue, frappe]] },
	})

const BANK = 'lms.lms.quizzes.questions.get_question_bank'

describe('a bank question', () => {
	it('loads through a POST and resolves the document', async () => {
		const { requests } = install(() => message({ name: 'Q-1' }))
		await expect(getQuestion('Q-1')).resolves.toEqual({ name: 'Q-1' })
		expect(requests[0].method).toBe('POST')
		expect(methodOf(requests[0])).toBe('frappe.client.get')
		expect(JSON.parse(requests[0].data)).toEqual({
			doctype: 'LMS Question',
			name: 'Q-1',
		})
	})

	it('rejects a failed save with the server message', async () => {
		install(() => ({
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
		const { requests } = install((req) =>
			methodOf(req) === BANK
				? message([{ name: 'Q-1', question: 'One', type: 'Choices' }])
				: undefined
		)
		const wrapper = mountSdk(QuestionBankPanel, {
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
		const { requests } = install((req) =>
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
		const wrapper = mountSdk(Quizzes, {
			global: {
				provide: {
					$user: {
						data: {
							can_review_assessments: true,
							can_author_assessments: true,
							can_manage_all_records: true,
						},
					},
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
		const { requests } = install((req) => {
			if (req.url === '/api/resource/LMS Quiz/QZ-1')
				return { data: { data: QUIZ } }
			if (methodOf(req) === 'frappe.client.has_permission')
				return message({ has_permission: true })
			return respond?.(req) ?? message({})
		})
		const wrapper = mountSdk(QuizForm, {
			props: { quizID: 'QZ-1' },
			shallow: true,
			global: {
				provide: {
					$user: {
						data: {
							can_author_assessments: true,
							can_review_assessments: true,
						},
					},
				},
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
	it("keeps grading open on one's own submission after a save", async () => {
		const row = { name: 'r1', question_type: 'Open Ended', marks: 0 }
		const { requests } = install((req) => {
			if (req.url === '/api/resource/LMS Quiz Submission/QS-1')
				return {
					data: {
						data: {
							name: 'QS-1',
							member: 'eve@example.com',
							result: [row],
						},
					},
				}
			if (methodOf(req) === GRADE)
				return message({ name: 'QS-1', result: [{ ...row, marks: 2 }] })
			return message(methodOf(req).endsWith('.can_grade_own_submission'))
		})
		const { vm } = mountSdk(QuizSubmission, {
			props: { submission: 'QS-1' },
			shallow: true,
			global: {
				provide: {
					$user: {
						data: {
							name: 'eve@example.com',
							can_review_assessments: true,
						},
					},
				},
			},
		})
		await flushPromises()
		expect(vm.canGrade).toBe(true)
		vm.submissionDetails.doc.result[0].marks = '2'
		vm.saveSubmission()
		await flushPromises()
		expect(requests.some((req) => methodOf(req) === GRADE)).toBe(true)
		expect(vm.canGrade).toBe(true)
	})

	it('grades through the grading method and takes the saved doc', async () => {
		const doc = {
			name: 'QS-1',
			result: [{ name: 'r1', question_type: 'Open Ended', marks: 0 }],
		}
		const { requests } = install((req) => {
			if (req.url === '/api/resource/LMS Quiz Submission/QS-1')
				return { data: { data: doc } }
			if (methodOf(req) === GRADE)
				return message({
					...doc,
					result: [{ ...doc.result[0], marks: 2 }],
				})
			return message([])
		})
		const wrapper = mountSdk(QuizSubmission, {
			props: { submission: 'QS-1' },
			shallow: true,
			global: {
				provide: {
					$user: {
						data: {
							can_review_assessments: true,
							can_grade_assignments: true,
						},
					},
				},
			},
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

const SUBMISSION_API =
	'lms.lms.doctype.lms_assignment_submission.lms_assignment_submission'

describe('an assignment', () => {
	it('loads the learner submission after the assignment, and again after a save', async () => {
		const { requests } = install((req) => {
			const method = methodOf(req)
			if (method.endsWith('.get_assignment'))
				return message({
					title: 'Essay',
					question: 'Why?',
					type: 'Text',
				})
			if (method.endsWith('.get_submission'))
				return message({
					name: 'AS-1',
					username: 'ann',
					status: 'Not Graded',
					answer: 'Because',
				})
			return message('AS-1')
		})
		const wrapper = mountSdk(Assignment, {
			props: {
				assignmentID: 'A-1',
				submissionName: 'AS-1',
				embedded: true,
			},
			shallow: true,
			global: { provide: { $user: { data: { username: 'ann' } } } },
		})
		await flushPromises()
		expect(wrapper.vm.answer).toBe('Because')
		wrapper.vm.submitAssignment()
		await flushPromises()

		expect(requests.map((req) => [req.method, methodOf(req)])).toEqual([
			[
				'GET',
				'lms.lms.doctype.lms_assignment.lms_assignment.get_assignment',
			],
			['GET', `${SUBMISSION_API}.get_submission`],
			['POST', `${SUBMISSION_API}.save_own_submission`],
			['GET', `${SUBMISSION_API}.get_submission`],
		])
	})
})

describe('grading an assignment', () => {
	const mountGrader = (grader = { can_grade_assignments: 1 }, saved = {}) => {
		const { requests } = install((req) => {
			const method = methodOf(req)
			if (method.endsWith('.get_assignment'))
				return message({
					title: 'Essay',
					question: 'Why?',
					type: 'Text',
				})
			if (method.endsWith('.get_submission'))
				return message({
					name: 'AS-1',
					username: 'ann',
					status: 'Not Graded',
					comments: 'Saved',
					...saved,
				})
			return message('AS-1')
		})
		const wrapper = mountSdk(Assignment, {
			props: { assignmentID: 'A-1', submissionName: 'AS-1' },
			shallow: true,
			global: {
				provide: {
					$user: {
						data: { username: 'eve', ...grader },
					},
				},
			},
		})
		return { requests, wrapper }
	}

	it('keeps unsaved comments when the grade changes, and saves both', async () => {
		const { requests, wrapper } = mountGrader()
		await flushPromises()
		wrapper.vm.comments = 'Draft'
		wrapper.vm.submissionDoc.status = 'Pass'
		await flushPromises()
		expect(wrapper.vm.comments).toBe('Draft')

		wrapper.vm.submitAssignment()
		await flushPromises()
		const grade = requests.find((req) =>
			methodOf(req).endsWith('.grade_submission')
		)
		expect(JSON.stringify(grade)).toContain('Draft')
		expect(JSON.stringify(grade)).toContain('Pass')
	})

	it('lets staff answer and grade their own where the server allows it', async () => {
		const own = { username: 'eve', can_grade_own: true }
		const { requests, wrapper } = mountGrader(
			{ can_review_assessments: true },
			own
		)
		await flushPromises()
		expect(wrapper.vm.canGradeSubmission).toBe(true)
		wrapper.vm.submissionDoc.status = 'Pass'
		wrapper.vm.submitAssignment()
		await flushPromises()
		expect(
			requests
				.map(methodOf)
				.filter((method) => /save|grade_/.test(method))
		).toEqual([
			`${SUBMISSION_API}.save_own_submission`,
			`${SUBMISSION_API}.grade_submission`,
		])

		const refused = mountGrader(
			{ can_review_assessments: true, can_grade_assignments: 1 },
			{ ...own, can_grade_own: false }
		)
		await flushPromises()
		expect(refused.wrapper.vm.canGradeSubmission).toBe(false)
	})
})

describe('a submissions page', () => {
	const config = {
		doctype: 'LMS Assignment Submission',
		fields: ['name'],
		orderBy: 'creation desc',
		columns: [],
		filters: [],
		parentCrumb: { label: 'Assignments' },
		title: 'Submissions',
		pageTitle: 'Submissions',
		emptyName: 'Submissions',
		emptyIcon: '',
		getRowRoute: () => ({}),
	}
	const mountPage = (pageConfig) => {
		const { requests } = install((req) => {
			if (req.url.endsWith('/count')) return { data: { data: 3 } }
			if (req.url.startsWith('/api/resource/'))
				return { data: { data: [{ name: 'S-1' }] } }
			return message(
				methodOf(req).endsWith('_count') ? 3 : [{ name: 'S-1' }]
			)
		})
		const wrapper = mountSdk(SubmissionsPage, {
			props: { config: pageConfig },
			global: { stubs: { ListPage: true } },
		})
		return { requests, wrapper }
	}

	it('reads the doctype a page at a time and counts it', async () => {
		const { requests, wrapper } = mountPage(config)
		await flushPromises()
		const list = requests.find((req) =>
			req.url.startsWith('/api/resource/')
		)
		expect(list.method).toBe('GET')
		expect(list.params).toMatchObject({
			limit: 24,
			order_by: 'creation desc',
		})
		expect(wrapper.vm.totalSubmissions.data).toBe(3)
		expect(wrapper.vm.rows).toEqual([{ name: 'S-1' }])
	})

	it("reads a learner's own rows through the list method, with POST for the filters dict", async () => {
		const { requests, wrapper } = mountPage({
			...config,
			listUrl: 'lms.own.get_own_submissions',
			countUrl: 'lms.own.get_own_submission_count',
		})
		await flushPromises()
		expect(
			requests.map((req) => [req.method, methodOf(req).split('?')[0]])
		).toEqual([
			['POST', 'lms.own.get_own_submissions'],
			['POST', 'lms.own.get_own_submission_count'],
		])
		expect(JSON.parse(requests[0].data)).toMatchObject({
			limit_start: 0,
			limit_page_length: 24,
		})
		expect(wrapper.vm.totalSubmissions.data).toBe(3)
	})

	it('offers the member filter, whose search refuses learners, to staff only', () => {
		const filtersFor = (data) =>
			mountSdk(ProgrammingExerciseSubmissions, {
				global: {
					stubs: { SubmissionsPage: true },
					provide: { $user: { data } },
				},
			})
				.getComponent({ name: 'SubmissionsPage' })
				.props('config')
				.filters.map((filter) => filter.key)
		expect(filtersFor({ username: 'ann' })).toEqual(['exercise', 'status'])
		expect(filtersFor({ can_review_assessments: true })).toContain(
			'member.username'
		)
	})
})

describe('the assignment form', () => {
	it('loads the record and saves it through set_value', async () => {
		const doc = {
			name: 'A-1',
			title: 'Essay',
			type: 'Text',
			question: '<p>Why?</p>',
		}
		const { requests } = install((req) => {
			if (req.url === '/api/resource/LMS Assignment/A-1')
				return { data: { data: doc } }
			if (methodOf(req) === 'frappe.client.has_permission')
				return message({ has_permission: true })
			return message(doc)
		})
		const wrapper = mountSdk(AssignmentForm, {
			props: { assignmentID: 'A-1' },
			shallow: true,
			global: {
				provide: {
					$user: {
						data: {
							can_review_assessments: true,
							can_author_assessments: true,
							can_manage_all_records: true,
						},
					},
				},
			},
		})
		await flushPromises()
		expect(wrapper.vm.assignment.title).toBe('Essay')
		wrapper.vm.assignment.title = 'Long essay'
		wrapper.vm.saveAssignment()
		await flushPromises()

		const save = requests.find(
			(req) => methodOf(req) === 'frappe.client.set_value'
		)
		expect(save.method).toBe('POST')
		expect(JSON.parse(save.data)).toMatchObject({
			doctype: 'LMS Assignment',
			name: 'A-1',
			fieldname: { title: 'Long essay', type: 'Text' },
		})
	})
})

describe('programming exercises', () => {
	it('lists them a page at a time and counts them through get_count', async () => {
		held.roles = ['LMS Instructor']
		resetPermissions()
		const { requests } = install((req) =>
			req.url.startsWith('/api/resource/')
				? { data: { data: [{ name: 'PE-1' }] } }
				: req.url.endsWith('/meta')
				? {
						data: {
							data: {
								permissions: [
									{ role: 'LMS Instructor', read: 1 },
								],
							},
						},
				  }
				: message(1)
		)
		const wrapper = mountSdk(ProgrammingExercises, {
			shallow: true,
			global: {
				provide: {
					$user: {
						data: {
							can_review_assessments: true,
							can_author_assessments: true,
							can_manage_all_records: true,
						},
					},
					$dayjs: () => ({}),
				},
			},
		})
		await flushPromises()
		const list = requests.find((req) =>
			req.url.startsWith('/api/resource/')
		)
		expect(list.params).toMatchObject({
			limit: 24,
			order_by: 'modified desc',
		})
		const count = requests.find(
			(req) => methodOf(req) === 'frappe.client.get_count'
		)
		expect(count.method).toBe('POST')
		expect(wrapper.vm.totalExercises.data.message).toBe(1)
	})

	it('saves an edit through set_value', async () => {
		const doc = {
			name: 'PE-1',
			title: 'Sum',
			language: 'Python',
			problem_statement: '<p>Add</p>',
			test_cases: [{ input: '1', expected_output: '1', hidden: 0 }],
		}
		const { requests } = install((req) => {
			if (req.url === '/api/resource/LMS Programming Exercise/PE-1')
				return { data: { data: doc } }
			if (methodOf(req) === 'frappe.client.has_permission')
				return message({ has_permission: true })
			return message(doc)
		})
		const wrapper = mountSdk(ProgrammingExerciseForm, {
			props: { exerciseID: 'PE-1' },
			shallow: true,
			global: {
				provide: {
					$user: {
						data: {
							can_review_assessments: true,
							can_author_assessments: true,
							can_manage_all_records: true,
						},
					},
				},
			},
		})
		await flushPromises()
		expect(wrapper.vm.exercise.title).toBe('Sum')
		wrapper.vm.exercise.title = 'Sum two'
		await flushPromises()
		await wrapper.vm.autosave.flush()

		const save = requests.find(
			(req) => methodOf(req) === 'frappe.client.set_value'
		)
		expect(save.method).toBe('POST')
		expect(JSON.parse(save.data)).toMatchObject({
			doctype: 'LMS Programming Exercise',
			name: 'PE-1',
			fieldname: { title: 'Sum two' },
		})
	})

	it('loads the exercise and the stored submission through GET', async () => {
		const EXERCISE_API =
			'lms.lms.doctype.lms_programming_exercise_submission.lms_programming_exercise_submission'
		const { requests } = install((req) =>
			methodOf(req).endsWith('.get_exercise')
				? message({ name: 'PE-1', language: 'Python', test_cases: [] })
				: message({ name: 'PS-1', username: 'ann', code: 'print(1)' })
		)
		const wrapper = mountSdk(ProgrammingExerciseSubmission, {
			props: { exerciseID: 'PE-1', submissionID: 'PS-1', embedded: true },
			shallow: true,
			global: {
				provide: { $user: { data: { name: 'ann', username: 'ann' } } },
			},
		})
		await flushPromises()
		expect(requests.map((req) => [req.method, methodOf(req)])).toEqual([
			['GET', `${EXERCISE_API}.get_submission`],
			['GET', `${EXERCISE_API}.get_exercise`],
		])
		expect(wrapper.vm.submissionDoc.code).toBe('print(1)')
	})

	it('reads the message off a failed request', () => {
		expect(
			messageOf({ message: 'Exercise not found', httpStatus: 404 })
		).toBe('Exercise not found')
		expect(messageOf(new Error('offline'))).toBe('offline')
	})
})

describe('an assessment', () => {
	const ACCESS = 'lms.lms.access.assessment'

	it('asks for its authors only once it has a name', async () => {
		const { requests } = install(() =>
			message({ authors: [{ username: 'ann' }] })
		)
		const name = ref(null)
		const info = effectScope().run(() =>
			useAssessmentAuthors('LMS Quiz', name)
		)
		await flushPromises()
		expect(requests).toEqual([])
		name.value = 'QZ-1'
		await flushPromises()
		expect(requests.map((req) => [req.method, methodOf(req)])).toEqual([
			['GET', `${ACCESS}.get_assessment_authors`],
		])
		expect(info.value.authors).toEqual([{ username: 'ann' }])
	})

	it('loads its sharing on open and shows what a save returns', async () => {
		const { requests } = install((req) => {
			const method = methodOf(req)
			if (method.endsWith('.get_assessment_access'))
				return message({
					general_access: 'Restricted',
					people: [],
					can_share: 1,
				})
			if (method.endsWith('.set_assessment_access'))
				return message({
					general_access: 'All staff',
					people: [],
					can_share: 1,
				})
			return message([])
		})
		const wrapper = mountSdk(AssessmentShare, {
			props: { doctype: 'LMS Quiz', name: 'QZ-1' },
			shallow: true,
		})
		await flushPromises()
		expect(requests).toEqual([])
		wrapper.vm.open = true
		await flushPromises()
		wrapper.vm.save({ general_access: 'All staff' })
		await flushPromises()

		expect(requests.map((req) => [req.method, methodOf(req)])).toEqual([
			['GET', `${ACCESS}.get_assessment_access`],
			['POST', 'lms.lms.users.people_search.search_users_by_role'],
			['POST', `${ACCESS}.set_assessment_access`],
		])
		expect(wrapper.vm.info.general_access).toBe('All staff')
	})

	it('previews a quiz block from the quiz record', async () => {
		const { requests } = install(() =>
			message({ name: 'QZ-1', title: 'Basics', questions: [] })
		)
		const wrapper = mountSdk(AssessmentBlockPreview, {
			props: { kind: 'quiz', name: 'QZ-1' },
			shallow: true,
		})
		await flushPromises()
		expect(requests.map((req) => [req.method, methodOf(req)])).toEqual([
			['POST', 'frappe.client.get'],
		])
		expect(wrapper.vm.details.doc.title).toBe('Basics')
	})

	it('adds one to a batch and refreshes the batch list', async () => {
		const { requests } = install(() => message({ name: 'AS-1' }))
		const wrapper = mountSdk(AssessmentForm, {
			props: { batchName: 'B-1' },
			shallow: true,
			global: {
				provide: {
					$user: {
						data: {
							can_review_assessments: true,
							can_author_assessments: true,
							can_manage_all_records: true,
						},
					},
				},
			},
		})
		wrapper.vm.assessmentType = 'LMS Quiz'
		wrapper.vm.assessment = 'QZ-1'
		wrapper.vm.submit()
		await flushPromises()
		const insert = requests.find(
			(req) =>
				methodOf(req) ===
				'lms.lms.batches.assessments.add_batch_assessments'
		)
		expect(insert.method).toBe('POST')
		expect(JSON.parse(insert.data)).toMatchObject({
			batch: 'B-1',
			assessments: [
				{ assessment_type: 'LMS Quiz', assessment_name: 'QZ-1' },
			],
		})
	})
})
