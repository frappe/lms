import { afterEach, describe, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'

enableAutoUnmount(afterEach)

const { resources } = vi.hoisted(() => ({
	resources: {} as Record<string, any>,
}))

vi.mock('@/components/HeaderButton.vue', () => ({
	default: { inheritAttrs: false, template: `<button v-bind="$attrs" />` },
}))

vi.mock('frappe-ui', async () => {
	const { reactive } = await import('vue')
	return {
		createResource: (options: any) => {
			const resource = reactive({
				data: null as any,
				loading: false,
				reload: vi.fn(),
				submit: vi.fn(),
				setData: (data: any) => (resource.data = data),
			})
			resources[options.url] = resource
			return resource
		},
		toast: { error: vi.fn() },
		Dialog: {
			props: ['open', 'title'],
			template: `<div v-if="open" role="dialog"><slot /></div>`,
		},
		Select: {
			props: ['modelValue', 'options', 'disabled'],
			emits: ['update:modelValue'],
			template: `<select :value="modelValue" :disabled="disabled" @change="$emit('update:modelValue', $event.target.value)"><option v-for="o in options" :key="o.value" :value="o.value">{{ o.label }}</option></select>`,
		},
		FormControl: { template: `<input data-testid="add-people" />` },
		Avatar: { template: `<span />` },
		Button: { inheritAttrs: false, template: `<button v-bind="$attrs" />` },
	}
})

import AssessmentShare from '@/components/Assessment/AssessmentShare.vue'

// The template reaches `__` through globalProperties, as main.js installs it.
const global = { mocks: { __: (globalThis as any).__ } }

const ACCESS = {
	general_access: 'Restricted',
	can_share: true,
	people: [
		{ username: 'ana', full_name: 'Ana', user_image: null, access: 'write' },
		{ username: 'ben', full_name: 'Ben', user_image: null, access: 'read' },
	],
}

async function openDialog() {
	const wrapper = mount(AssessmentShare, {
		props: { doctype: 'LMS Quiz', name: 'quiz-1', title: 'Quiz' },
		global,
	})
	await wrapper.get('[data-testid="assessment-share"]').trigger('click')
	resources['lms.lms.access.assessment.get_assessment_access'].data = ACCESS
	await flushPromises()
	return wrapper
}

describe('AssessmentShare', () => {
	it('removes one person and keeps the others with their access', async () => {
		const wrapper = await openDialog()
		await wrapper.get('[aria-label="Remove Ben"]').trigger('click')
		expect(
			resources['lms.lms.access.assessment.set_assessment_access'].submit
		).toHaveBeenCalledWith({
			doctype: 'LMS Quiz',
			name: 'quiz-1',
			general_access: 'Restricted',
			people: [{ username: 'ana', access: 'write' }],
		})
	})

	it('changes general access and keeps the people', async () => {
		const wrapper = await openDialog()
		await wrapper
			.get('[data-testid="assessment-general-access"]')
			.setValue('All staff')
		expect(
			resources['lms.lms.access.assessment.set_assessment_access'].submit
		).toHaveBeenCalledWith(
			expect.objectContaining({
				general_access: 'All staff',
				people: [
					{ username: 'ana', access: 'write' },
					{ username: 'ben', access: 'read' },
				],
			})
		)
	})

	it('is read-only for a viewer', async () => {
		const wrapper = mount(AssessmentShare, {
			props: { doctype: 'LMS Quiz', name: 'quiz-1' },
			global,
		})
		await wrapper.get('[data-testid="assessment-share"]').trigger('click')
		resources['lms.lms.access.assessment.get_assessment_access'].data = {
			...ACCESS,
			can_share: false,
		}
		await flushPromises()
		expect(wrapper.find('[data-testid="add-people"]').exists()).toBe(false)
		expect(wrapper.find('[aria-label="Remove Ben"]').exists()).toBe(false)
	})
})
