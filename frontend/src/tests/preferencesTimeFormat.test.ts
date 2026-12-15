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
	createResource: () =>
		reactive({
			data: null,
			loading: false,
			submit: vi.fn(() => Promise.resolve()),
			reload: vi.fn(() => Promise.resolve()),
		}),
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
	setTimeFormat('12-hour')
})

describe('Preferences Time Format control', () => {
	it('defaults unset time_format to 12-hour without dirtying and updates live on save', async () => {
		setActivePinia(createPinia())
		const doc = reactive<Record<string, unknown>>({
			text_direction: null,
			time_format: null,
		})
		const saveSubmit = vi.fn(() => Promise.resolve())
		const settings = reactive({
			doc,
			isDirty: false,
			save: { submit: saveSubmit, loading: false },
		})

		const wrapper = mount(Preferences, {
			props: { label: 'General', data: settings },
			global: {
				provide: { $user: { data: { is_system_manager: true } } },
				mocks: { __: (text: string) => text },
			},
		})

		const select = wrapper.find<HTMLSelectElement>('[data-test="time-format"]')
		expect(select.element.value).toBe('12-hour')
		// Reading the default for display must not mutate the unloaded field.
		expect(doc.time_format).toBeNull()

		settings.isDirty = true
		await select.setValue('24-hour')
		await flushPromises()

		expect(doc.time_format).toBe('24-hour')
		expect(saveSubmit).toHaveBeenCalledTimes(1)
		expect(getTimeFormat()).toBe('24-hour')
	})
})

describe('TimeRangeField', () => {
	it('binds dynamic time format and zero-pads single-digit Frappe Time bounds', async () => {
		const wrapper = mount(TimeRangeField, {
			props: { start: '9:00:00', end: '14:30:00' },
			global: { mocks: { __: (text: string) => text } },
		})

		const [startPicker, endPicker] = wrapper.findAll(
			'[data-testid="time-picker"]'
		)
		expect(startPicker.attributes('data-format')).toBe('h:mm A')
		expect(startPicker.attributes('data-max')).toBe('14:30')
		expect(endPicker.attributes('data-min')).toBe('09:00')

		setTimeFormat('24-hour')
		await flushPromises()
		expect(startPicker.attributes('data-format')).toBe('HH:mm')
		expect(endPicker.attributes('data-format')).toBe('HH:mm')
	})
})
