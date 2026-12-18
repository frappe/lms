import { afterEach, describe, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { reactive } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import { getTimeFormat, setTimeFormat } from '@/utils/timeFormat'

vi.stubGlobal('__', (text: string) => text)
enableAutoUnmount(afterEach)

vi.mock('frappe-ui', () => ({
	Combobox: { template: '<div />' },
	Select: {
		props: ['modelValue', 'options'],
		emits: ['update:modelValue'],
		template: `<select :value="modelValue" @change="$emit('update:modelValue', $event.target.value)">
			<option v-for="o in options" :key="o.value" :value="o.value">{{ o.label }}</option>
		</select>`,
	},
	TimePicker: {
		props: ['modelValue', 'format', 'min', 'max', 'placeholder'],
		emits: ['update:modelValue'],
		template: `<input data-testid="time-picker" :data-format="format" :data-min="min ?? ''" :data-max="max ?? ''" :value="modelValue ?? ''" />`,
	},
	createDocumentResource: () => ({
		doc: {},
		isDirty: false,
		save: { submit: vi.fn(() => Promise.resolve()), loading: false },
	}),
	createResource: ({ url }: { url: string }) =>
		url === 'lms.lms.api.set_system_preferences'
			? savePreferences
			: reactive({
					data: {
						language: 'en',
						time_zone: 'Asia/Kolkata',
						timezones: ['Asia/Kolkata'],
						time_format: 'HH:mm:ss',
						time_formats: ['HH:mm:ss', 'HH:mm'],
					},
					reload: vi.fn(() => Promise.resolve()),
				}),
}))

const savePreferences = vi.hoisted(() => ({
	submit: vi.fn(() => Promise.resolve()),
}))

vi.mock('@/components/Controls/Link.vue', () => ({
	default: { template: '<div />' },
}))
vi.mock('@/components/Layouts/settings/desktop/SettingsFields.vue', () => ({
	default: { template: '<div />' },
}))
vi.mock('@/components/Layouts/settings/desktop/SettingsLayout.vue', () => ({
	default: { template: '<div><slot /></div>' },
}))

import Preferences from '@/components/Settings/Preferences.vue'
import TimeRangeField from '@/components/InlineEdit/TimeRangeField.vue'

afterEach(() => {
	setTimeFormat('HH:mm')
})

describe('Preferences Time Format control', () => {
	it("saves System Settings' time format and applies it", async () => {
		setActivePinia(createPinia())
		const wrapper = mount(Preferences, {
			props: {
				label: 'General',
				data: reactive({
					doc: {},
					isDirty: false,
					save: { submit: vi.fn(), loading: false },
				}),
			},
			global: {
				provide: { $user: { data: { is_system_manager: true } } },
				mocks: { __: (text: string) => text },
			},
		})

		const select = wrapper.find<HTMLSelectElement>('[data-test="time-format"]')
		expect(select.element.value).toBe('HH:mm:ss')

		await select.setValue('HH:mm')
		await flushPromises()

		expect(savePreferences.submit).toHaveBeenCalledWith({
			language: 'en',
			time_zone: 'Asia/Kolkata',
			time_format: 'HH:mm',
		})
		expect(getTimeFormat()).toBe('HH:mm')
	})
})

describe('TimeRangeField', () => {
	it('follows the time format and zero-pads Frappe Time bounds', async () => {
		const wrapper = mount(TimeRangeField, {
			props: { start: '9:00:00', end: '14:30:00' },
			global: { mocks: { __: (text: string) => text } },
		})

		const [startPicker, endPicker] = wrapper.findAll(
			'[data-testid="time-picker"]'
		)
		expect(startPicker.attributes('data-format')).toBe('HH:mm')
		expect(startPicker.attributes('data-max')).toBe('14:30')
		expect(endPicker.attributes('data-min')).toBe('09:00')

		setTimeFormat('HH:mm:ss')
		await flushPromises()
		expect(endPicker.attributes('data-format')).toBe('HH:mm:ss')
	})
})
