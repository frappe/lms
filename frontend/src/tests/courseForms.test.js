import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, shallowMount } from '@vue/test-utils'
import { defineComponent, reactive } from 'vue'
import { installFrappe, message, methodOf } from './helpers/frappe'

const { push } = vi.hoisted(() => ({ push: vi.fn() }))
vi.mock('vue-router', async (importOriginal) => ({
	...(await importOriginal()),
	useRouter: () => ({ push, options: { history: { state: {} } } }),
	useRoute: () => ({ hash: '', query: {}, params: {} }),
}))
vi.mock('@/stores/session', () => ({ sessionStore: () => ({ brand: {} }) }))
vi.mock('@/data/can', () => ({
	useCan: () => ({ data: { value: true } }),
	can: () => true,
	resetPermissions: () => {},
}))
vi.mock('@/composables/useFormRoute', () => ({
	useFormRoute: () => ({ close: vi.fn(), saveAndReplace: vi.fn() }),
}))

import { FrappeVue, useFrappeGetCall } from '@/data'
import CourseCertification from '@/pages/Courses/CourseCertification.vue'
import CourseEnrollmentForm from '@/pages/Forms/CourseEnrollmentForm.vue'
import EnrollStudentsForm from '@/components/Enrollment/EnrollStudentsForm.vue'

let requests
let frappe
const serve = (respond) => ({ requests, frappe } = installFrappe(respond))
// Its own SDK app per test, so no cached read carries over.
const withFrappe = (provide) => ({
	plugins: [[FrappeVue, frappe]],
	provide,
})

beforeEach(() => push.mockReset())

describe('the certification page', () => {
	const mountAs = (user) =>
		shallowMount(CourseCertification, {
			props: { courseName: 'c1' },
			global: withFrappe({ $user: user, $dayjs: () => ({}) }),
		})

	it('waits for the user, then reads the details by GET', async () => {
		serve(() => message({ title: 'Python', can_book_evaluation: true }))
		const user = reactive({ data: null })
		mountAs(user)
		await flushPromises()
		expect(requests).toHaveLength(0)
		user.data = { name: 'ada' }
		await flushPromises()
		expect(requests[0].method).toBe('GET')
		expect(methodOf(requests[0])).toContain(
			'lms.lms.certificates.issuing.get_certification_details'
		)
		expect(push).not.toHaveBeenCalled()
	})

	it('sends someone who cannot book an evaluation back to the course', async () => {
		serve(() => message({ title: 'Python', can_book_evaluation: false }))
		mountAs(reactive({ data: { name: 'ada' } }))
		await flushPromises()
		expect(push).toHaveBeenCalledWith({
			name: 'CourseDetail',
			params: { courseName: 'c1' },
		})
	})
})

describe('enrolling students in a course', () => {
	it("refreshes this course's students and stats on the tab behind", async () => {
		serve(() => message({ name: 'c1', instructors: [] }))
		const STATS = 'lms.lms.dashboard.course.get_course_dashboard_stats'
		const reads = defineComponent({
			setup() {
				useFrappeGetCall(
					'lms.lms.dashboard.course.get_course_students',
					{
						course: 'c1',
					}
				)
				useFrappeGetCall(STATS, { course: 'c1' })
				useFrappeGetCall(STATS, { course: 'c2' })
				return () => null
			},
		})
		shallowMount(reads, { global: withFrappe({}) })
		const wrapper = shallowMount(CourseEnrollmentForm, {
			props: { courseName: 'c1' },
			global: withFrappe({
				$user: {
					data: {
						can_manage_all_records: true,
						can_publish: true,
						can_manage_learning: true,
					},
				},
			}),
		})
		await flushPromises()
		requests.splice(0)
		wrapper.findComponent(EnrollStudentsForm).vm.$emit('enrolled', {
			added: [],
		})
		await flushPromises()
		// Two: the other course's stats stay as they are.
		expect(
			requests.map((req) => methodOf(req).split('?')[0]).sort()
		).toEqual([
			'lms.lms.dashboard.course.get_course_dashboard_stats',
			'lms.lms.dashboard.course.get_course_students',
		])
	})
})
