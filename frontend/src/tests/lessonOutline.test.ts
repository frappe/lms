import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { FrappeVue } from '@/data'
import type { FrappeConfig } from '@/data'
import { installFrappe, message, methodOf } from './helpers/frappe'
import type { MockRequest } from './helpers/frappe'

vi.mock('vue-router', async (importOriginal) => ({
	...(await importOriginal<typeof import('vue-router')>()),
	useRoute: () => ({ query: {} }),
}))
vi.mock('@/composables/useCourseEndSteps', () => ({
	useCourseEndSteps: () => ({ stepsDue: 0, passed: false }),
}))

// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import StudentLessonSidebar from '@/components/StudentLessonSidebar.vue'
// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import VideoStatistics from '@/components/Modals/VideoStatistics.vue'

const OUTLINE =
	'lms.lms.doctype.course_chapter.course_chapter.get_course_outline'

let requests: MockRequest[]
let frappe: FrappeConfig

beforeEach(() => {
	;({ requests, frappe } = installFrappe((req) =>
		methodOf(req) === OUTLINE
			? message([
					{
						name: 'CH-1',
						title: 'Basics',
						lessons: [{ name: 'L-1', number: '1-1', title: 'Intro' }],
					},
			  ])
			: { data: { data: [{ name: 'W-1', source: 'v.mp4', watch_time: '5' }] } }
	))
})

describe('the lesson sidebar', () => {
	it('reads the outline with progress, as the lesson page does', async () => {
		const wrapper = mount(StudentLessonSidebar, {
			props: { courseName: 'C-1' },
			global: { plugins: [[FrappeVue, frappe]], stubs: { RouterLink: true } },
		})
		await flushPromises()
		expect(
			requests.map((req) => [
				req.method,
				methodOf(req),
				Object.fromEntries(req.params),
			])
		).toEqual([['GET', OUTLINE, { course: 'C-1', progress: 'true' }]])
		expect(wrapper.text()).toContain('Basics')
	})

	it('waits for a course name', async () => {
		mount(StudentLessonSidebar, {
			props: { courseName: '' },
			global: { plugins: [[FrappeVue, frappe]], stubs: { RouterLink: true } },
		})
		await flushPromises()
		expect(requests).toEqual([])
	})
})

describe('video statistics', () => {
	it('loads every watcher once a lesson is picked', async () => {
		const wrapper = mount(VideoStatistics, {
			props: { modelValue: false, lessonName: '' },
			global: {
				plugins: [[FrappeVue, frappe]],
				stubs: { Dialog: true, RouterLink: true },
			},
		})
		await flushPromises()
		expect(requests).toEqual([])
		await wrapper.setProps({ lessonName: 'L-1' })
		await flushPromises()
		const [req] = requests
		expect([req.method, req.url]).toEqual([
			'GET',
			'/api/resource/LMS Video Watch Duration',
		])
		expect(JSON.parse(req.params.filters)).toEqual([['lesson', '=', 'L-1']])
		expect(req.params.limit).toBe(10000)
	})
})
