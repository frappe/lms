/**
 * Enrolling, for a learner or in Student view, says so and opens the first lesson at once,
 * rather than leaving a Start learning button on screen, to press or to wait beside.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { reactive } from 'vue'

const state = vi.hoisted(() => ({
	push: vi.fn(),
	success: vi.fn(),
	call: vi.fn(async () => ({})),
	error: vi.fn(),
}))

vi.mock('frappe-ui', () => ({
	Alert: { template: '<div class="alert" />' },
	Button: {
		emits: ['click'],
		template: '<button @click="$emit(\'click\')"><slot name="prefix" /><slot /></button>',
	},
	Tooltip: { template: '<div><slot /></div>' },
	call: state.call,
	createResource: () => ({ data: null, reload: () => {}, submit: vi.fn() }),
	toast: { success: state.success, warning: vi.fn(), error: state.error },
}))
vi.mock('vue-router', () => ({
	useRouter: () => ({ push: state.push }),
	// The address never changes here, so Student view opens the lesson after its short wait.
	useRoute: () => ({ query: { studentView: 'not-enrolled' } }),
}))
vi.mock('@/components/CertificationLinks.vue', () => ({ default: { render: () => null } }))
vi.mock('@/components/VideoPreview.vue', () => ({ default: { render: () => null } }))
vi.mock('@/components/Layouts/pages/PageHeader.vue', () => ({
	default: { render: () => null },
}))
vi.mock('@/components/StudentViewBar.vue', () => ({
	default: {
		name: 'StudentViewBar',
		props: ['modelValue'],
		emits: ['change', 'exit', 'update:modelValue'],
		template: '<div class="bar" />',
	},
}))
vi.mock('@/pages/Courses/CourseOverview.vue', () => ({
	default: {
		name: 'CourseOverview',
		props: ['preview'],
		emits: ['enroll'],
		template: '<div class="overview" />',
	},
}))

import CourseCardOverlay from '@/components/CourseCardOverlay.vue'
import CourseStudentView from '@/components/Courses/CourseStudentView.vue'

const firstLesson = (query?: Record<string, unknown>) => ({
	name: 'Lesson',
	params: { courseName: 'posh', chapterNumber: 1, lessonNumber: 1 },
	...(query ? { query } : {}),
})

beforeEach(() => {
	vi.useFakeTimers()
	state.push.mockReset()
	state.success.mockReset()
	state.error.mockReset()
	state.call.mockClear()
})
afterEach(() => vi.useRealTimers())

describe('Enroll Now for a learner', () => {
	it('says they are enrolled and opens the first lesson at once', async () => {
		const wrapper = mount(CourseCardOverlay, {
			props: { course: reactive({ data: { name: 'posh', lessons: 3 } }) } as never,
			global: {
				provide: { $user: { data: { name: 'learner@example.com' } } },
				mocks: { __: (globalThis as any).__ },
			},
		})
		const enroll = wrapper.findAll('button').find((b) => b.text().includes('Enroll Now'))
		await enroll!.trigger('click')
		await flushPromises()

		expect(state.success).toHaveBeenCalledWith('You are enrolled.')
		expect(state.push).toHaveBeenCalledWith(firstLesson())
	})
})

describe('Enroll Now for a learner who leaves at once', () => {
	it('does not open the lesson after they have left the page', async () => {
		const wrapper = mount(CourseCardOverlay, {
			props: { course: reactive({ data: { name: 'posh', lessons: 3 } }) } as never,
			global: {
				provide: { $user: { data: { name: 'learner@example.com' } } },
				mocks: { __: (globalThis as any).__ },
			},
		})
		let enrolled!: (value: object) => void
		state.call.mockImplementationOnce(() => new Promise((resolve) => (enrolled = resolve)))
		await wrapper.findAll('button').find((b) => b.text().includes('Enroll Now'))!.trigger('click')
		wrapper.unmount()
		enrolled({})
		await flushPromises()
		expect(state.push).not.toHaveBeenCalled()
	})
})

describe('Enroll Now on a course with no lessons yet', () => {
	it('says they are enrolled and shows the course as enrolled', async () => {
		const reload = vi.fn()
		const wrapper = mount(CourseCardOverlay, {
			props: { course: reactive({ data: { name: 'posh', lessons: 0 }, reload }) } as never,
			global: {
				provide: { $user: { data: { name: 'learner@example.com' } } },
				mocks: { __: (globalThis as any).__ },
			},
		})
		const enroll = wrapper.findAll('button').find((b) => b.text().includes('Enroll Now'))
		await enroll!.trigger('click')
		await flushPromises()
		await vi.advanceTimersByTimeAsync(3000)
		expect(state.success).toHaveBeenCalledWith('You are enrolled.')
		expect(state.push).not.toHaveBeenCalled()
		expect(reload).toHaveBeenCalled()
	})
})

describe('Enroll Now in Student view', () => {
	const mountView = (lessons = 3) =>
		mount(CourseStudentView, {
			props: {
				course: reactive({ data: { name: 'posh', lessons }, reload: vi.fn() }) as any,
				breadcrumbs: [],
			},
			global: { mocks: { __: (globalThis as any).__ } },
		})
	const shownAs = (wrapper: ReturnType<typeof mountView>) =>
		wrapper.findComponent({ name: 'CourseOverview' }).props('preview')

	it('enrolls the author and opens the first lesson at once, still as a learner', async () => {
		const wrapper = mountView()
		wrapper.findComponent({ name: 'CourseOverview' }).vm.$emit('enroll')
		// While it enrolls the course still shows as not enrolled, with no Start Learning.
		expect(shownAs(wrapper)).toBe('not-enrolled')
		await flushPromises()
		await vi.advanceTimersByTimeAsync(1000)

		expect(state.call).toHaveBeenCalledWith('lms.lms.student_view.enroll_self', {
			doctype: 'LMS Course',
			name: 'posh',
		})
		expect(state.success).toHaveBeenCalledWith('You are enrolled.')
		expect(state.push).toHaveBeenCalledWith(firstLesson({ studentView: 1 }))
		expect(shownAs(wrapper)).toBe('not-enrolled')
	})

	// Guards Back from the first lesson: the course came back as not enrolled, with Enroll Now
	// again. The bar is switched before the lesson opens, and the page is not drawn so meanwhile.
	it('switches the bar to Enrolled before the lesson opens, without drawing the page so', async () => {
		const wrapper = mountView()
		wrapper.findComponent({ name: 'CourseOverview' }).vm.$emit('enroll')
		await flushPromises()
		expect(wrapper.findComponent({ name: 'StudentViewBar' }).props('modelValue')).toBe('enrolled')
		expect(shownAs(wrapper)).toBe('not-enrolled')
		expect(state.push).not.toHaveBeenCalled()

		// The bar reports its own enrollment meanwhile: the page is not refreshed under the click.
		const reload = (wrapper.props('course') as any).reload
		wrapper.findComponent({ name: 'StudentViewBar' }).vm.$emit('change')
		expect(reload).not.toHaveBeenCalled()

		await vi.advanceTimersByTimeAsync(1000)
		expect(state.push).toHaveBeenCalledWith(firstLesson({ studentView: 1 }))
		expect(shownAs(wrapper)).toBe('not-enrolled')
	})

	// Guards Exit pressed while Enroll Now was still working: the lesson opened a moment later
	// and took the author back into Student view.
	it('does not open the lesson once the author has left the page', async () => {
		const early = mountView()
		early.findComponent({ name: 'CourseOverview' }).vm.$emit('enroll')
		early.unmount()
		await flushPromises()
		await vi.advanceTimersByTimeAsync(1000)
		expect(state.push).not.toHaveBeenCalled()
		expect(state.success).not.toHaveBeenCalled()

		const late = mountView()
		late.findComponent({ name: 'CourseOverview' }).vm.$emit('enroll')
		await flushPromises()
		late.unmount()
		await vi.advanceTimersByTimeAsync(1000)
		expect(state.push).not.toHaveBeenCalled()
	})

	it('only shows the enrolled course when the bar is switched by hand', async () => {
		const wrapper = mountView()
		const bar = wrapper.findComponent({ name: 'StudentViewBar' })
		bar.vm.$emit('update:modelValue', 'enrolled')
		bar.vm.$emit('change')
		await flushPromises()
		await vi.advanceTimersByTimeAsync(1000)
		expect(shownAs(wrapper)).toBe('enrolled')
		expect(state.success).not.toHaveBeenCalled()
		expect(state.push).not.toHaveBeenCalled()
	})

	it('shows a course with no lessons as enrolled, and stays on it', async () => {
		const wrapper = mountView(0)
		wrapper.findComponent({ name: 'CourseOverview' }).vm.$emit('enroll')
		await flushPromises()
		await vi.advanceTimersByTimeAsync(1000)
		expect(state.success).toHaveBeenCalledWith('You are enrolled.')
		expect(state.push).not.toHaveBeenCalled()
		expect(shownAs(wrapper)).toBe('enrolled')
	})

	// Guards a click that seemed to do nothing: the page waits for the server, so the button loads.
	it('tells the button when it ended without opening a lesson, and not when one opened', async () => {
		const done = vi.fn()
		mountView().findComponent({ name: 'CourseOverview' }).vm.$emit('enroll', done)
		await flushPromises()
		await vi.advanceTimersByTimeAsync(1000)
		expect(done).not.toHaveBeenCalled()

		mountView(0).findComponent({ name: 'CourseOverview' }).vm.$emit('enroll', done)
		await flushPromises()
		await vi.advanceTimersByTimeAsync(1000)
		expect(done).toHaveBeenCalledTimes(1)
	})

	// Guards a Start Learning button on the way to the lesson: the course can come back as
	// enrolled while Student view still shows it as not enrolled.
	it('shows Enroll Now in a not enrolled preview even when the course holds an enrollment', () => {
		const wrapper = mount(CourseCardOverlay, {
			props: {
				course: reactive({ data: { name: 'posh', lessons: 3, membership: { progress: 0 } } }),
				preview: 'not-enrolled',
			} as never,
			global: {
				provide: { $user: { data: { name: 'author@example.com' } } },
				mocks: { __: (globalThis as any).__ },
			},
		})
		expect(wrapper.text()).toContain('Enroll Now')
		expect(wrapper.text()).not.toContain('Start Learning')
	})

	it('loads the Enroll Now button while Student view enrolls its author', async () => {
		const wrapper = mount(CourseCardOverlay, {
			props: { course: reactive({ data: { name: 'posh', lessons: 3 } }), preview: 'not-enrolled' } as never,
			global: {
				provide: { $user: { data: { name: 'author@example.com' } } },
				mocks: { __: (globalThis as any).__ },
			},
		})
		const enroll = wrapper.findAll('button').find((b) => b.text().includes('Enroll Now'))
		await enroll!.trigger('click')
		await enroll!.trigger('click')
		const sent = wrapper.emitted('enroll')!
		expect(sent).toHaveLength(1)
		expect(typeof sent[0][0]).toBe('function')
	})

	it('says why when the author cannot be enrolled, and stays as it was', async () => {
		state.call.mockRejectedValueOnce(new Error('Only instructors of this course can use student view.'))
		const wrapper = mountView()
		wrapper.findComponent({ name: 'CourseOverview' }).vm.$emit('enroll')
		await flushPromises()
		await vi.advanceTimersByTimeAsync(1000)
		expect(state.error).toHaveBeenCalled()
		expect(state.push).not.toHaveBeenCalled()
		expect(shownAs(wrapper)).toBe('not-enrolled')
	})
})
