import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { installFrappe, message, methodOf } from './helpers/frappe'
import type { MockRequest, Respond } from './helpers/frappe'
import { FrappeVue } from '@/data'
import type { FrappeConfig } from '@/data'
// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import PeopleGroup from '@/components/InlineEdit/PeopleGroup.vue'
// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import ContactUsEmail from '@/components/ContactUsEmail.vue'

const { toast, dialog } = vi.hoisted(() => ({
	toast: { success: vi.fn(), error: vi.fn() },
	dialog: { confirm: vi.fn() },
}))
vi.mock('frappe-ui', async (importOriginal) => ({
	...(await importOriginal<typeof import('frappe-ui')>()),
	toast,
	dialog,
}))

let requests: MockRequest[]
let plugins: [typeof FrappeVue, FrappeConfig][]
/** The SDK, with this mount's swrv reading the same cache. */
const serve = (respond: Respond) => {
	const installed = installFrappe(respond)
	requests = installed.requests
	plugins = [[FrappeVue, installed.frappe]]
}
const called = () =>
	requests.map((req) => `${req.method} ${methodOf(req).split('.').pop()}`)
const sent = (req: MockRequest) =>
	req.method === 'GET' ? Object.fromEntries(req.params) : JSON.parse(req.data)

beforeEach(() => vi.clearAllMocks())

describe('PeopleGroup', () => {
	const PEOPLE = [{ name: 'ada@x.com', full_name: 'Ada', eligible_roles: [] }]
	const respond: Respond = (req) => {
		if (methodOf(req).endsWith('get_people_details')) return message(PEOPLE)
		if (methodOf(req).endsWith('search_people'))
			return message([{ name: 'bo@x.com', full_name: 'Bo' }])
		return message('bo@x.com')
	}
	const mountGroup = (modelValue: { member: string; role: string }[] = []) =>
		mount(PeopleGroup, {
			props: {
				doctype: 'LMS Course',
				name: 'c1',
				owner: 'ada@x.com',
				modelValue,
			},
			global: {
				plugins,
				provide: { $user: { data: { can_manage_all_records: true, can_publish: true, can_manage_learning: true } } },
				stubs: { MultiLink: true, Combobox: true },
			},
		})

	it('names the owner, searches owners on open and changes the owner', async () => {
		serve(respond)
		const wrapper = mountGroup()
		await flushPromises()
		const combobox = wrapper.findComponent({ name: 'Combobox' })
		combobox.vm.$emit('update:open', true)
		await flushPromises()
		expect(called()).toEqual(['POST get_people_details', 'POST search_people'])
		expect(sent(requests[1])).toEqual({
			doctype: 'LMS Course',
			role: 'owner',
			txt: '',
		})
		expect(
			combobox.props('options').map((o: { label: string }) => o.label)
		).toEqual(['Ada', 'Bo'])

		combobox.vm.$emit('update:modelValue', 'bo@x.com')
		const close = vi.fn()
		await dialog.confirm.mock.calls[0][0].actions[0].onClick({ close })
		await flushPromises()
		const change = requests.find((req) =>
			methodOf(req).endsWith('change_owner')
		)!
		expect(change.method).toBe('POST')
		expect(sent(change)).toEqual({
			doctype: 'LMS Course',
			name: 'c1',
			owner: 'bo@x.com',
		})
		expect(close).toHaveBeenCalled()
		expect(combobox.props('modelValue')).toBe('bo@x.com')
	})

	it('names the role picker with the person and the roles they hold', async () => {
		serve(respond)
		const wrapper = mountGroup([{ member: 'ada@x.com', role: 'Editor' }])
		await flushPromises()

		expect(wrapper.find('[aria-label="Roles of Ada: Editor"]').element.tagName).toBe(
			'BUTTON'
		)
	})
})

describe('ContactUsEmail', () => {
	const EditorStub = { template: '<div />' }

	it('sends the message through a POST and closes', async () => {
		serve(() => message(null))
		const wrapper = mount(ContactUsEmail, {
			props: { modelValue: true },
			global: {
				plugins,
				stubs: {
					Dialog: {
						template:
							'<div><slot /><slot name="actions" :close="close" /></div>',
						setup: () => ({ close: vi.fn() }),
					},
					RichTextEditor: EditorStub,
				},
			},
		})
		await wrapper.find('input').setValue('Hi')
		wrapper.findComponent(EditorStub).vm.$emit('change', '<p>Hello</p>')
		await wrapper.find('button').trigger('click')
		await flushPromises()
		expect(called()).toEqual(['POST send_contact_us_email'])
		expect(sent(requests[0])).toEqual({
			subject: 'Hi',
			content: '<p>Hello</p>',
		})
		expect(toast.success).toHaveBeenCalledWith('Email sent successfully')
	})
})
