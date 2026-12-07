import { describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { translate } from './helpers/translate'

vi.stubGlobal('__', translate)

vi.mock('frappe-ui', () => ({
	Dropdown: {
		props: ['options'],
		template: `<ul><li v-for="option in options">{{ option.label }}</li></ul>`,
	},
	Button: { template: '<button><slot /></button>' },
}))
vi.mock('@/components/HeaderButton.vue', () => ({
	default: { template: '<button />' },
}))

import CourseHeaderActions from '@/components/Courses/CourseHeaderActions.vue'

const menuFor = (user: Record<string, boolean>) =>
	mount(CourseHeaderActions, {
		props: {
			course: { data: { name: 'c', published: 1 } } as never,
			actions: {} as never,
			canPublish: false,
		},
		global: { provide: { $user: { data: user } }, mocks: { __: translate } },
	}).text()

describe('CourseHeaderActions', () => {
	it('offers Export to a System Manager only', () => {
		expect(menuFor({ is_system_manager: true })).toContain('Export')
		expect(menuFor({ is_moderator: true })).not.toContain('Export')
	})
})
