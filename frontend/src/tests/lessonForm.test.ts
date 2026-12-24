import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { FrappeVue } from '@/data'
import type { FrappeConfig } from '@/data'
import { installFrappe, message, methodOf } from './helpers/frappe'
import type { MockRequest, MockResponse } from './helpers/frappe'

vi.mock('@/components/BlockEditor.vue', () => ({
	default: {
		template: '<div />',
		methods: {
			isReady: () => Promise.resolve(),
			save: () => Promise.resolve({ blocks: [] }),
			render: () => Promise.resolve(),
			focus: () => {},
		},
	},
}))
vi.mock('@/utils/login', () => ({ redirectToLogin: vi.fn() }))
vi.mock('@/data/can', async (importOriginal) => ({
	...(await importOriginal<typeof import('@/data/can')>()),
	useCan: () => ({ data: ref(true) }),
}))

// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import LessonForm from '@/pages/LessonForm.vue'

const DETAILS = 'lms.lms.lessons.page.get_lesson_creation_details'
const lessonNamed = (name: string) =>
	message({ chapter: { name: 'CH-1' }, lesson: { name, title: 'Intro' } })

let requests: MockRequest[]
let frappe: FrappeConfig
let answers: Record<string, MockResponse[]>

beforeEach(() => {
	answers = {}
	;({ requests, frappe } = installFrappe(
		(req) => answers[methodOf(req)]?.shift() ?? message({ name: 'L-NEW' })
	))
})

const called = () => requests.map((req) => [req.method, methodOf(req)])

const open = async (props: Record<string, string> = {}) => {
	const wrapper = mount(LessonForm, {
		props: {
			courseName: 'C-1',
			chapterNumber: '1',
			lessonNumber: '2',
			...props,
		},
		global: {
			plugins: [[FrappeVue, frappe]],
			provide: { $user: { data: { can_manage_all_records: true, can_publish: true, can_manage_learning: true } } },
		},
	})
	await flushPromises()
	return { wrapper, vm: wrapper.vm as any }
}

describe('the lesson form', () => {
	it('saves an edit, finding the lesson again after a rename', async () => {
		answers[DETAILS] = [lessonNamed('L-OLD'), lessonNamed('L-RENAMED')]
		answers['frappe.client.set_value'] = [
			{ status: 404, data: { exc_type: 'DoesNotExistError' } },
		]
		const { vm, wrapper } = await open()
		expect(vm.lesson.title).toBe('Intro')

		vm.lesson.title = 'Intro, renamed'
		vm.saveLesson()
		await flushPromises()
		expect(called()).toEqual([
			['GET', DETAILS],
			['POST', 'frappe.client.set_value'],
			['GET', DETAILS],
			['POST', 'frappe.client.set_value'],
		])
		expect(JSON.parse(requests[3].data)).toMatchObject({
			doctype: 'Course Lesson',
			name: 'L-RENAMED',
			fieldname: { title: 'Intro, renamed' },
		})
		expect(wrapper.emitted('saved')).toEqual([
			[
				{
					name: 'L-RENAMED',
					title: 'Intro, renamed',
					include_in_preview: false,
					isNew: false,
				},
			],
		])
	})

	it('creates a draft lesson once it is named, without loading one', async () => {
		answers['lms.lms.lessons.editing.create_lesson'] = [message('L-DRAFT')]
		const { vm, wrapper } = await open({ draftChapter: 'CH-1' })
		vm.lesson.title = 'Fresh'
		await vm.createDraftLesson()
		expect(called()).toEqual([
			['POST', 'lms.lms.lessons.editing.create_lesson'],
		])
		expect(JSON.parse(requests[0].data)).toEqual({
			chapter: 'CH-1',
			title: 'Fresh',
		})
		expect(wrapper.emitted('created')).toEqual([
			[{ name: 'L-DRAFT', chapter: 'CH-1' }],
		])
		expect(vm.lessonName()).toBe('L-DRAFT')
	})
})
