/**
 * The Plan tab saves an AI course's title and description in place. The Settings tab
 * saves the whole course from its own copy, so that copy must take the new text too,
 * or its next save puts the old headings back.
 */
import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { reactive } from 'vue'

const calls = vi.hoisted(() => ({ list: [] as [string, any][] }))

vi.mock('frappe-ui', () => ({
	call: vi.fn(async (method: string, args: any) => {
		calls.list.push([method, args])
		const saved = {
			name: 'phish',
			title: 'Old title',
			short_introduction: 'Old line',
			ai_goal: 'Spot phishing',
			status: 'Ready',
			lessons: [],
			sources: [],
			documents: [],
			files: {},
		}
		if (method.endsWith('save_ai_course')) return { ...saved, ...args.values }
		return saved
	}),
	toast: { error: vi.fn() },
	Button: { template: '<button><slot /></button>' },
	FormControl: { template: '<div />' },
	LoadingIndicator: { template: '<span />' },
}))

import AICoursePlan from '@/components/Courses/AICoursePlan.vue'
import { COURSE_FORM } from '@/composables/useRecordForm'

describe('AI course Plan tab headings', () => {
	it('puts a saved title into the Settings form, so its next save keeps it', async () => {
		const formDoc = reactive<Record<string, unknown>>({
			title: 'Old title',
			short_introduction: 'Old line',
			ai_goal: 'Spot phishing',
		})
		const wrapper = mount(AICoursePlan, {
			props: {
				course: reactive({ data: { name: 'phish' }, reload: vi.fn() }) as any,
			},
			global: {
				provide: { [COURSE_FORM as symbol]: { resource: { doc: formDoc } } },
				mocks: { __: (globalThis as any).__ },
				stubs: {
					CharacterAvatar: true,
					AddMaterialMenu: true,
					CourseOutline: {
						props: ['courseName', 'editorLinks'],
						template: '<div data-testid="outline" :data-course="courseName" :data-editor-links="editorLinks" />',
					},
					MaterialList: true,
					CategoryField: true,
					RichTextField: true,
				},
			},
		})
		await flushPromises()

		const title = wrapper.find('textarea[aria-label="Course title"]')
		await title.setValue('Spot a fake invoice')
		await title.trigger('blur')
		await flushPromises()

		expect(calls.list.at(-1)).toEqual([
			'lms.lms.ai.api.save_ai_course',
			{ course: 'phish', values: { title: 'Spot a fake invoice' } },
		])
		expect(formDoc.title).toBe('Spot a fake invoice')
		expect(formDoc.short_introduction).toBe('Old line')
	})
})
