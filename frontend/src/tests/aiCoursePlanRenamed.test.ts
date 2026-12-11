/**
 * A course made without a title takes a name from its title once it has one, so its address
 * stops saying untitled-course-3. A Plan tab open on the old name moves to the new address.
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { reactive } from 'vue'

vi.mock('frappe-ui', () => ({
	call: vi.fn(async () => ({
		name: 'application-and-data-security-essentials',
		title: 'Application and Data Security Essentials',
		short_introduction: '',
		ai_goal: '',
		status: 'Ready',
		lessons: [],
		sources: [],
		documents: [],
		files: {},
	})),
	toast: { error: vi.fn() },
	Button: { template: '<button><slot /></button>' },
	FormControl: { template: '<div />' },
	LoadingIndicator: { template: '<span />' },
}))

import AICoursePlan from '@/components/Courses/AICoursePlan.vue'
import { COURSE_FORM } from '@/composables/useRecordForm'

const realLocation = window.location
afterEach(() => {
	Object.defineProperty(window, 'location', { value: realLocation, configurable: true })
})

describe('a course renamed after its title', () => {
	it('opens the Plan tab at the new address', async () => {
		const replace = vi.fn()
		Object.defineProperty(window, 'location', {
			configurable: true,
			value: {
				pathname: '/lms/courses/untitled-course-3',
				search: '?tab=plan',
				hash: '#plan',
				replace,
			},
		})
		mount(AICoursePlan, {
			props: {
				course: reactive({ data: { name: 'untitled-course-3' }, reload: vi.fn() }) as any,
			},
			global: {
				provide: { [COURSE_FORM as symbol]: { resource: { doc: reactive({}) } } },
				mocks: { __: (globalThis as any).__ },
				stubs: {
					CharacterAvatar: true,
					AddMaterialMenu: true,
					MaterialList: true,
					AILessonDialog: true,
					CategoryField: true,
					RichTextField: true,
				},
			},
		})
		await flushPromises()

		expect(replace).toHaveBeenCalledWith(
			'/lms/courses/application-and-data-security-essentials?tab=plan#plan'
		)
	})
})
