// Plain JS: the SFCs and modules under test have no type declarations.
import { describe, expect, it, vi } from 'vitest'
import { defineComponent, ref } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { getQuestion, createQuestion } from '@/composables/useQuestionDoc'
import QuestionBankPanel from '@/components/Quiz/QuestionBankPanel.vue'
import Quizzes from '@/pages/Quizzes.vue'
import { installFrappe, message, methodOf } from './helpers/frappe'

vi.mock('vue-router', async (importOriginal) => ({
	...(await importOriginal()),
	useRouter: () => ({ push: vi.fn(), currentRoute: ref({ query: {} }) }),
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
