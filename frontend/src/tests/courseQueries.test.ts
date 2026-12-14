import { beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { FrappeVue, useFrappeCache, useFrappeQuery } from '@/data'
import type { FrappeConfig } from '@/data'
import {
	OUTLINE_METHOD,
	applyLessonCompletion,
	courseDetailsQuery,
	courseOutlineQuery,
} from '@/data/queries/courses'
import { installFrappe, message, methodOf } from './helpers/frappe'
import type { MockRequest, Respond } from './helpers/frappe'

vi.mock('vue-router', async (importOriginal) => ({
	...(await importOriginal<typeof import('vue-router')>()),
	useRoute: () => ({ query: {} }),
	useRouter: () => ({ push: vi.fn() }),
}))

const DETAILS = 'lms.lms.doctype.lms_course.lms_course.get_course_details'

const outline = (locked = 0) => [
	{
		name: 'CH-1',
		title: 'Basics',
		lessons: [
			{ name: 'L-1', number: '1-1', is_complete: false, locked: 0 },
			{ name: 'L-2', number: '1-2', is_complete: false, locked },
		],
	},
]

let requests: MockRequest[]
let frappe: FrappeConfig
const install = (respond: Respond) =>
	({ requests, frappe } = installFrappe(respond))
const keyOf = (query: { key: unknown }) =>
	(query.key as () => readonly unknown[])()

describe('a lesson completion from realtime', () => {
	const own = courseOutlineQuery('C-1', { progress: true })
	const details = courseDetailsQuery('C-1')
	const seed = (locked: number) => {
		frappe.cache.setData(keyOf(own), { message: outline(locked) })
		frappe.cache.setData(keyOf(details), {
			message: { name: 'C-1', membership: { progress: 0 } },
		})
	}
	const complete = () =>
		applyLessonCompletion(useFrappeCache(), {
			course: 'C-1',
			lesson: 'L-1',
			progress: 50,
		})

	beforeEach(() => install(() => message(outline())))

	it('marks the lesson done and sets the course progress without a request', async () => {
		seed(0)
		complete()
		await flushPromises()
		const lessons = frappe.cache.get<any>(keyOf(own))!.data.message[0].lessons
		expect(lessons.map((row: any) => row.is_complete)).toEqual([true, false])
		expect(
			frappe.cache.get<any>(keyOf(details))!.data.message.membership.progress
		).toBe(50)
		expect(requests).toHaveLength(0)
	})

	it('leaves another course and the outline without progress alone', () => {
		const other = courseOutlineQuery('C-2', { progress: true })
		const plain = courseOutlineQuery('C-1')
		frappe.cache.setData(keyOf(other), { message: outline() })
		frappe.cache.setData(keyOf(plain), { message: outline() })
		complete()
		for (const query of [other, plain])
			expect(
				frappe.cache.get<any>(keyOf(query))!.data.message[0].lessons[0]
					.is_complete
			).toBe(false)
	})

	it.each([
		[0, 1],
		[1, 2],
	])(
		'refetches a shown outline only when it has a locked lesson (locked=%i)',
		async (locked, reads) => {
			install(() => message(outline(locked)))
			const Page = defineComponent({
				setup() {
					useFrappeQuery(own)
					return () => h('div')
				},
			})
			mount(Page, { global: { plugins: [[FrappeVue, frappe]] } })
			await flushPromises()
			complete()
			await flushPromises()
			expect(requests.map(methodOf)).toEqual(Array(reads).fill(OUTLINE_METHOD))
		}
	)
})
