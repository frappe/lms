/**
 * Enrolling, for a learner or in Student view, says so and opens the first lesson three seconds
 * later, rather than leaving a Start learning button to press next.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { reactive } from 'vue'

const state = vi.hoisted(() => ({
	push: vi.fn(),
	success: vi.fn(),
	call: vi.fn(async () => ({})),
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
	toast: { success: state.success, warning: vi.fn(), error: vi.fn() },
}))
vi.mock('vue-router', () => ({ useRouter: () => ({ push: state.push }) }))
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
})
afterEach(() => vi.useRealTimers())

describe('Enroll Now for a learner', () => {
	it('says they are enrolled and opens the first lesson three seconds later', async () => {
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

		expect(state.success).toHaveBeenCalledWith('You are enrolled. Opening the first lesson.')
		await vi.advanceTimersByTimeAsync(2900)
		expect(state.push).not.toHaveBeenCalled()
		await vi.advanceTimersByTimeAsync(100)
		expect(state.push).toHaveBeenCalledWith(firstLesson())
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

	it('opens the first lesson, still as a learner, once enrolled', async () => {
		const wrapper = mountView()
		wrapper.findComponent({ name: 'CourseOverview' }).vm.$emit('enroll')
		await flushPromises()
		expect(wrapper.findComponent({ name: 'StudentViewBar' }).props('modelValue')).toBe(
			'enrolled'
		)
		// The bar enrolls, then reports the change.
		wrapper.findComponent({ name: 'StudentViewBar' }).vm.$emit('change')
		expect(state.success).toHaveBeenCalledWith('You are enrolled. Opening the first lesson.')
		await vi.advanceTimersByTimeAsync(3000)
		expect(state.push).toHaveBeenCalledWith(firstLesson({ studentView: 1 }))
	})

	it('only shows the enrolled course when the bar is switched by hand', async () => {
		const wrapper = mountView()
		const bar = wrapper.findComponent({ name: 'StudentViewBar' })
		bar.vm.$emit('update:modelValue', 'enrolled')
		bar.vm.$emit('change')
		await vi.advanceTimersByTimeAsync(3000)
		expect(state.success).not.toHaveBeenCalled()
		expect(state.push).not.toHaveBeenCalled()
	})

	it('stays on a course that has no lessons yet', async () => {
		const wrapper = mountView(0)
		wrapper.findComponent({ name: 'CourseOverview' }).vm.$emit('enroll')
		await flushPromises()
		wrapper.findComponent({ name: 'StudentViewBar' }).vm.$emit('change')
		await vi.advanceTimersByTimeAsync(3000)
		expect(state.success).toHaveBeenCalledWith('You are enrolled.')
		expect(state.push).not.toHaveBeenCalled()
	})

	it('does not leave the page after it is closed', async () => {
		const wrapper = mountView()
		wrapper.findComponent({ name: 'CourseOverview' }).vm.$emit('enroll')
		await flushPromises()
		wrapper.findComponent({ name: 'StudentViewBar' }).vm.$emit('change')
		wrapper.unmount()
		await vi.advanceTimersByTimeAsync(3000)
		expect(state.push).not.toHaveBeenCalled()
	})
})
