/**
 * Tests for PaymentGatewayForm.vue.
 *
 * Two bugs, both user-reported:
 *
 * 1. Creating a gateway left the draft holding what was typed. `isDirty` reads
 *    the draft while creating, so the dirty guard stopped the form on its way
 *    out and offered to discard changes that were already saved.
 * 2. Credentials rendered in clear text. The form routed on the Frappe
 *    fieldtype, and GoCardless declares `access_token` / `webhooks_secret` as
 *    plain Data, so neither reached Password.
 */
import { describe, expect, it, vi } from 'vitest'
import { nextTick, ref } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'

const { calls, dirtyChecks, failProviders } = vi.hoisted(() => ({
	calls: { value: [] as { method: string; args: any }[] },
	dirtyChecks: { value: [] as (() => boolean)[] },
	failProviders: { value: false },
}))

// GoCardless as the site actually ships it: two secrets typed as Data.
const GOCARDLESS_FIELDS = [
	{
		name: 'gateway_name',
		label: 'Payment Gateway Name',
		type: 'Data',
		reqd: 1,
	},
	{ name: 'access_token', label: 'Access Token', type: 'Data', reqd: 1 },
	{ name: 'webhooks_secret', label: 'Webhooks Secret', type: 'Data' },
	{ name: 'use_sandbox', label: 'Use Sandbox', type: 'checkbox', default: '0' },
]

// Stripe as the site ships it. `publishable_key` is Data and is meant to be:
// it is published to the browser by design.
const STRIPE_FIELDS = [
	{
		name: 'gateway_name',
		label: 'Payment Gateway Name',
		type: 'Data',
		reqd: 1,
	},
	{ name: 'publishable_key', label: 'Publishable Key', type: 'Data', reqd: 1 },
	{ name: 'secret_key', label: 'Secret Key', type: 'Password', reqd: 1 },
]

// Mpesa as the site ships it. `consumer_key` is Data but is half of a Basic
// auth pair — server-side, and not public the way Stripe's key is.
const MPESA_FIELDS = [
	{ name: 'consumer_key', label: 'Consumer Key', type: 'Data', reqd: 1 },
	{ name: 'consumer_secret', label: 'Consumer Secret', type: 'Password' },
	{ name: 'till_number', label: 'Till Number', type: 'Data' },
]

vi.mock('frappe-ui', () => {
	const control = (name: string) => ({
		name,
		props: [
			'modelValue',
			'label',
			'type',
			'options',
			'placeholder',
			'required',
		],
		emits: ['update:modelValue'],
		template: `<div :data-control="'${name}'" :data-field="label">
			<input :value="modelValue" @input="$emit('update:modelValue', $event.target.value)" />
		</div>`,
	})
	const call = (method: string, args: any) => {
		calls.value.push({ method, args })
		if (method === 'frappe.client.get_list' && failProviders.value)
			return Promise.reject(new Error('offline'))
		if (method === 'frappe.client.get_list' && args.doctype === 'DocType')
			return Promise.resolve([
				{ name: 'GoCardless Settings', issingle: 0 },
				{ name: 'Stripe Settings', issingle: 0 },
				{ name: 'Mpesa Settings', issingle: 0 },
			])
		if (method === 'frappe.client.get_list') return Promise.resolve([])
		if (method === 'lms.lms.payments.get_new_gateway_fields')
			return Promise.resolve(
				{
					'Stripe Settings': STRIPE_FIELDS,
					'Mpesa Settings': MPESA_FIELDS,
				}[args.doctype as string] ?? GOCARDLESS_FIELDS
			)
		return Promise.resolve(null)
	}
	return {
		call,
		frappeRequest: ({ url, params }: { url: string; params: any }) =>
			call(url, params),
		createDocumentResource: () => ({ doc: {}, isDirty: false }),
		toast: { success: vi.fn(), error: vi.fn() },
		FormControl: control('FormControl'),
		Password: control('Password'),
		Combobox: {
			name: 'Combobox',
			props: ['modelValue', 'options'],
			emits: ['update:modelValue'],
			template: '<div data-testid="provider" />',
		},
		LoadingIndicator: { template: '<div />' },
		Switch: {
			name: 'Switch',
			props: ['modelValue'],
			emits: ['update:modelValue'],
			template: '<button data-testid="switch" />',
		},
	}
})

vi.mock('@/components/Layouts/settings/desktop/SettingsLayout.vue', () => ({
	default: {
		props: ['title', 'unsaved', 'canSave', 'saving', 'saveLabel', 'showBack'],
		emits: ['save', 'back'],
		template: `<div>
			<button data-testid="save" @click="$emit('save')" />
			<slot />
		</div>`,
	},
}))

vi.mock('@/components/Controls/ImageUploadField.vue', () => ({
	default: { template: '<div />' },
}))

// The guard registers a checker; that checker is exactly what the router reads
// in beforeEach, so asserting on it is asserting on the modal.
vi.mock('@/composables/useDirtyGuard', () => ({
	useDirtyGuard: (isDirty: () => boolean) => dirtyChecks.value.push(isDirty),
}))

vi.mock('@/composables/useSettingsListResource', () => ({
	reloadSettingsLists: vi.fn(() => Promise.resolve()),
}))

vi.mock('@/composables/useSettingsSave', () => ({
	useSaveState: () => ({ saving: ref(false) }),
	runSave: async (_state: unknown, opts: any) => {
		await opts.run()
		await opts.after?.()
	},
}))

vi.mock('@/utils', () => ({ cleanError: (e: any) => String(e) }))

vi.stubGlobal('__', (text: string) => text)

async function mountNewGateway(providerDoctype = 'GoCardless Settings') {
	calls.value = []
	dirtyChecks.value = []
	const { NEW_GATEWAY } = await import(
		'@/components/Settings/PaymentGateways/paymentGateways'
	)
	const { default: PaymentGatewayForm } = await import(
		'@/components/Settings/PaymentGateways/PaymentGatewayForm.vue'
	)
	const wrapper = mount(PaymentGatewayForm, {
		props: { name: NEW_GATEWAY },
		global: { mocks: { __: (text: string) => text } },
	})
	await flushPromises()

	// Pick GoCardless, which loads its fields and seeds the draft.
	wrapper
		.findComponent({ name: 'Combobox' })
		.vm.$emit('update:modelValue', providerDoctype)
	await flushPromises()
	await nextTick()
	return wrapper
}

const controlFor = (wrapper: any, label: string) =>
	wrapper.find(`[data-field="${label}"]`).attributes('data-control')

const isDirty = () => dirtyChecks.value.some((check) => check())

describe('PaymentGatewayForm credentials', () => {
	it('masks a secret the provider declares as plain Data', async () => {
		const wrapper = await mountNewGateway()

		// Both are `Data` in GoCardless Settings; the fieldtype alone would
		// have left them readable.
		expect(controlFor(wrapper, 'Access Token')).toBe('Password')
		expect(controlFor(wrapper, 'Webhooks Secret')).toBe('Password')
	})

	it('does not mask a key that is published on purpose', async () => {
		// Stripe hands this one to the browser by design. Masking it would be
		// the regression, so it is exempted by name AND doctype.
		const wrapper = await mountNewGateway('Stripe Settings')

		expect(controlFor(wrapper, 'Publishable Key')).toBe('FormControl')
		expect(controlFor(wrapper, 'Secret Key')).toBe('Password')
	})

	it('masks a credential whose name merely says key', async () => {
		// Mpesa's consumer_key is server-side, half of a Basic auth pair. The
		// rule defaults to masking, so only the explicitly public ones are
		// readable — a name containing `key` is not enough to exempt it.
		const wrapper = await mountNewGateway('Mpesa Settings')

		expect(controlFor(wrapper, 'Consumer Key')).toBe('Password')
		expect(controlFor(wrapper, 'Consumer Secret')).toBe('Password')
		expect(controlFor(wrapper, 'Till Number')).toBe('FormControl')
	})
})

describe('PaymentGatewayForm after creating', () => {
	it('is dirty once a credential is typed', async () => {
		const wrapper = await mountNewGateway()
		expect(isDirty()).toBe(false)

		await wrapper
			.find('[data-field="Payment Gateway Name"] input')
			.setValue('my-gateway')
		expect(isDirty()).toBe(true)
	})

	it('is clean again once the gateway is saved', async () => {
		const wrapper = await mountNewGateway()
		await wrapper
			.find('[data-field="Payment Gateway Name"] input')
			.setValue('my-gateway')
		expect(isDirty()).toBe(true)

		await wrapper.find('[data-testid="save"]').trigger('click')
		await flushPromises()

		// The insert happened...
		expect(calls.value.some((c) => c.method === 'frappe.client.insert')).toBe(
			true
		)
		// ...and nothing is left for the guard to stop the form over.
		expect(isDirty()).toBe(false)
	})
})

describe('PaymentGatewayForm without providers', () => {
	// Nothing could be added from an empty picker, so it leaves rather than
	// sitting there with no way to retry.
	it('goes back to the list when the providers fail to load', async () => {
		failProviders.value = true
		const logged = vi.spyOn(console, 'error').mockImplementation(() => {})
		try {
			const wrapper = await mountNewGateway()
			expect(wrapper.emitted('back')).toHaveLength(1)
		} finally {
			failProviders.value = false
			logged.mockRestore()
		}
	})
})
