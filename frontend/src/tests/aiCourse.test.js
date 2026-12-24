import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { installFrappe, message, methodOf } from './helpers/frappe'

const { toast } = vi.hoisted(() => ({ toast: { error: vi.fn() } }))
vi.mock('frappe-ui', async (importOriginal) => ({
	...(await importOriginal()),
	toast,
}))

import AddLinkDialog from '@/components/Courses/AddLinkDialog.vue'

let requests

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
