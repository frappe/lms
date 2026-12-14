/**
 * The AI course's own settings change the course form's copy, so the page's Save button saves them
 * and leaving asks about them, like every other setting.
 */
import { describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { reactive } from 'vue'

const call = vi.hoisted(() => vi.fn())
const form = vi.hoisted(() => ({ resource: { doc: null as any }, markDirty: vi.fn() }))

vi.mock('frappe-ui', () => ({ call, FormControl: { template: '<input />' } }))
vi.mock('@/composables/useRecordForm', () => ({ injectCourseForm: () => form }))
vi.mock('@/pages/Courses/CourseForm.vue', () => ({ default: { template: '<div><slot /></div>' } }))
vi.mock('@/components/InlineEdit/SettingsGroup.vue', () => ({
	default: { template: '<div><slot /></div>' },
}))
vi.mock('@/components/InlineEdit/SettingRow.vue', () => ({
	default: { template: '<div><slot name="control" /></div>' },
}))
vi.mock('@/components/InlineEdit/SettingField.vue', () => ({ default: { template: '<div />' } }))
vi.mock('@/components/InlineEdit/SettingSwitch.vue', () => ({
	default: {
		props: ['label', 'modelValue'],
		emits: ['update:modelValue'],
		template:
			'<button :data-label="label" @click="$emit(\'update:modelValue\', !modelValue)">{{ label }}</button>',
	},
}))

import AICourseSettings from '@/components/Courses/AICourseSettings.vue'

describe('Settings of an AI course', () => {
	it('mark the form changed and save nothing on their own', async () => {
		form.resource.doc = reactive({ name: 'posh', require_sign_off: 0 })
		const wrapper = mount(AICourseSettings, {
			props: { course: { data: { name: 'posh' } } as any },
			global: { mocks: { __: (globalThis as any).__ } },
		})
		await wrapper.find('[data-label="Sign-off in person"]').trigger('click')
		expect(form.resource.doc.require_sign_off).toBe(1)
		expect(form.markDirty).toHaveBeenCalled()
		expect(call).not.toHaveBeenCalled()
		expect(wrapper.text()).not.toContain('Key ideas')
	})
})
