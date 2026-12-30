/**
 * An AI course has no course overview, so its Plan tab holds the category every course needs
 * before its settings can be saved, and the about text learners read.
 */
import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { reactive } from 'vue'

const calls = vi.hoisted(() => [] as [string, any][])

vi.mock('frappe-ui', () => ({
	call: vi.fn(async (method: string, args: any) => {
		calls.push([method, args])
		return {
			name: 'posh',
			title: 'POSH',
			short_introduction: 'Know the policy',
			category: args?.values?.category ?? null,
			description: args?.values?.description ?? '<p>About it.</p>',
			ai_goal: 'Know the policy',
			status: 'Ready',
			sources: [],
			documents: [],
			files: {},
			lessons: [],
		}
	}),
	toast: { error: vi.fn() },
	Button: { template: '<button><slot /></button>' },
	Tooltip: { template: '<span><slot /></span>' },
	FormControl: { template: '<div />' },
	LoadingIndicator: { template: '<span />' },
}))

import AICoursePlan from '@/components/Courses/AICoursePlan.vue'
import { COURSE_FORM } from '@/composables/useRecordForm'

const CategoryField = {
	name: 'CategoryField',
	props: ['modelValue', 'missing'],
	emits: ['update:modelValue'],
	template: '<div class="category" />',
}

const RichTextField = {
	name: 'RichTextField',
	props: ['modelValue', 'missing'],
	emits: ['update:modelValue'],
	template: '<div class="about" />',
}

const mountPlan = async (missing = false) => {
	const formDoc = reactive<Record<string, unknown>>({})
	const wrapper = mount(AICoursePlan, {
		props: { course: reactive({ data: { name: 'posh' }, reload: vi.fn() }) as any },
		global: {
			provide: {
				[COURSE_FORM as symbol]: {
					resource: { doc: formDoc },
					isMissing: (key: string) => missing && key === 'category',
				},
			},
			mocks: { __: (globalThis as any).__ },
			stubs: {
				CharacterAvatar: true,
				AddMaterialMenu: true,
				CourseOutline: {
					props: ['courseName', 'editorLinks'],
					template: '<div data-testid="outline" :data-course="courseName" :data-editor-links="editorLinks" />',
				},
				MaterialList: true,
				CategoryField,
				RichTextField,
			},
		},
	})
	await flushPromises()
	return { wrapper, formDoc }
}

describe('Plan tab category', () => {
	it('saves the category picked, into the settings form too', async () => {
		const { wrapper, formDoc } = await mountPlan()
		calls.length = 0
		wrapper.findComponent(CategoryField).vm.$emit('update:modelValue', 'Safety')
		await flushPromises()
		expect(calls).toEqual([
			['lms.lms.ai.api.save_ai_course', { course: 'posh', values: { category: 'Safety' } }],
		])
		expect(wrapper.findComponent(CategoryField).props('modelValue')).toBe('Safety')
		expect(formDoc.category).toBe('Safety')
	})

	it('rings the field when the settings could not be saved without one', async () => {
		const { wrapper } = await mountPlan(true)
		expect(wrapper.findComponent(CategoryField).props('missing')).toBe(true)
	})

	it('saves the about text once typing stops', async () => {
		vi.useFakeTimers()
		const { wrapper, formDoc } = await mountPlan()
		const field = wrapper.findComponent(RichTextField)
		expect(field.props('modelValue')).toBe('<p>About it.</p>')
		calls.length = 0
		field.vm.$emit('update:modelValue', '<p>Who')
		field.vm.$emit('update:modelValue', '<p>Who it is for.</p>')
		expect(calls).toEqual([])
		await vi.advanceTimersByTimeAsync(800)
		await flushPromises()
		vi.useRealTimers()
		expect(calls).toEqual([
			[
				'lms.lms.ai.api.save_ai_course',
				{ course: 'posh', values: { description: '<p>Who it is for.</p>' } },
			],
		])
		expect(formDoc.description).toBe('<p>Who it is for.</p>')
	})
})
