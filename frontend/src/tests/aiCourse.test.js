import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { installFrappe, message, methodOf } from './helpers/frappe'

const { toast } = vi.hoisted(() => ({ toast: { error: vi.fn() } }))
vi.mock('frappe-ui', async (importOriginal) => ({
	...(await importOriginal()),
	toast,
}))
vi.mock('@/pages/Courses/CourseForm.vue', () => ({
	default: { template: '<div><slot /></div>' },
}))

import { FormControl } from 'frappe-ui'
import AICourseSettings from '@/components/Courses/AICourseSettings.vue'
import AddLinkDialog from '@/components/Courses/AddLinkDialog.vue'

let requests
const AI = { name: 'c1', key_ideas: 5, require_passing_score: 0 }

describe('AI course settings', () => {
	beforeEach(() => {
		toast.error.mockReset()
	})

	const mountWith = async (failSave = false) => {
		requests = installFrappe((req) =>
			failSave && methodOf(req).endsWith('save_ai_course')
				? {
						status: 417,
						data: {
							_server_messages: JSON.stringify([
								JSON.stringify({ message: 'Too many' }),
							]),
						},
				  }
				: message(AI)
		).requests
		const wrapper = mount(AICourseSettings, {
			props: { course: { data: { name: 'c1' } } },
			global: {
				stubs: {
					SettingsGroup: { template: '<div><slot /></div>' },
					SettingRow: {
						template: '<div><slot name="control" /></div>',
					},
					SettingSwitch: true,
					SettingField: true,
					FormControl: true,
				},
			},
		})
		await flushPromises()
		return wrapper
	}

	it('loads the AI course by POST', async () => {
		await mountWith()
		expect(requests.map((req) => [req.method, methodOf(req)])).toEqual([
			['POST', 'lms.lms.ai.api.get_ai_course'],
		])
	})

	it('shows the server message and reloads when a save fails', async () => {
		const wrapper = await mountWith(true)
		wrapper.findComponent(FormControl).vm.$emit('update:modelValue', '7')
		await flushPromises()
		expect(toast.error).toHaveBeenCalledWith('Too many')
		expect(requests.map(methodOf)).toEqual([
			'lms.lms.ai.api.get_ai_course',
			'lms.lms.ai.api.save_ai_course',
			'lms.lms.ai.api.get_ai_course',
		])
	})
})

describe('adding a link to the material', () => {
	const shell = {
		FormShell: { template: '<div><slot /><slot name="actions" /></div>' },
		HeaderButton: {
			props: ['loading'],
			emits: ['click'],
			template: '<button @click="$emit(\'click\')" />',
		},
	}
	const mountWith = (failed) => {
		requests = installFrappe(() =>
			failed
				? {
						status: 417,
						data: {
							_server_messages: JSON.stringify([
								JSON.stringify({
									message: 'Page needs a login',
								}),
							]),
						},
				  }
				: message([{ title: 'Policy' }])
		).requests
		return mount(AddLinkDialog, {
			props: { ensureCourse: () => Promise.resolve('c1') },
			global: { stubs: shell },
		})
	}

	it('posts the link and hands back the sources', async () => {
		const wrapper = mountWith(false)
		await wrapper.find('input').setValue('https://example.com/posh')
		await wrapper.find('button').trigger('click')
		await flushPromises()
		expect(requests[0].method).toBe('POST')
		expect(methodOf(requests[0])).toBe('lms.lms.ai.api.add_url')
		expect(wrapper.emitted('added')).toEqual([[[{ title: 'Policy' }]]])
		expect(wrapper.emitted('close')).toHaveLength(1)
	})

	it('shows why a link was refused and stays open', async () => {
		const wrapper = mountWith(true)
		await wrapper.find('input').setValue('https://example.com/posh')
		await wrapper.find('button').trigger('click')
		await flushPromises()
		expect(wrapper.text()).toContain('Page needs a login')
		expect(wrapper.emitted('close')).toBeUndefined()
	})
})
