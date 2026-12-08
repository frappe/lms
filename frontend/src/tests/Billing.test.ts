/** Billing.vue: India state validation and checkout error surfacing. */
// A case-sensitive state whitelist that also omitted every union territory
// rejected "GUJARAT", and the rejection reached the user as an empty toast
// (toast.error was handed the raw Error), so the button looked dead.
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { reactive } from 'vue'
import Billing from '@/pages/Billing.vue'

type BillingAddress = Record<string, unknown>
type SubmittedCall = { url: string; params: { address: BillingAddress } }

const { toastMock, submitted, unhandled, routeQuery, pushMock } = vi.hoisted(
	() => ({
		toastMock: { success: vi.fn(), error: vi.fn() },
		submitted: [] as SubmittedCall[],
		unhandled: [] as unknown[],
		routeQuery: { value: {} as Record<string, unknown> },
		pushMock: vi.fn(),
	})
)

vi.mock('vue-router', () => ({
	useRoute: () => ({ query: routeQuery.value }),
	useRouter: () => ({ push: pushMock }),
}))

const ACCESS_URL = 'lms.lms.doctype.lms_payment.lms_payment.get_billing_details'
const SUMMARY_URL = 'lms.lms.doctype.lms_payment.lms_payment.get_order_summary'
const PAYMENT_URL = 'lms.lms.doctype.lms_payment.lms_payment.checkout'

let addressFixture: Record<string, unknown> | null = null

const FIELD_META = {
	billing_name: { reqd: 1 },
	address_line1: { reqd: 1 },
	city: { reqd: 1 },
	state: { reqd: 0 },
	country: { reqd: 1, default: 'India' },
	pincode: { reqd: 0 },
	phone: { reqd: 0 },
	source: { reqd: 0 },
	gstin: { reqd: 0 },
	pan: { reqd: 0 },
}

const SUMMARY = {
	title: 'Batch',
	original_amount_formatted: '₹ 2,000',
	gst_amount_formatted: '₹ 360',
	total_amount_formatted: '₹ 2,360',
	total_amount: 2360,
	gst_applied: 360,
}

type ResourceParams = { address: BillingAddress } & Record<string, unknown>
type ResourceHandlers = {
	validate?: (
		params: ResourceParams
	) => string | undefined | Promise<string | undefined>
	onSuccess?: (data: unknown) => void
	onError?: (error: Error) => void
}
type ResourceOptions = ResourceHandlers & {
	url: string
	params?: ResourceParams
	makeParams?: (values?: unknown) => ResourceParams
}

// Mirrors frappe-ui's resource contract closely enough for this page: makeParams
// builds the params, validate() runs after and aborts the fetch with a string
// message, and an absent onError leaves that rejection unhandled.
const createResourceMock = (opts: ResourceOptions) => {
	// reactive: the page renders off `resource.data`, so a plain object would
	// leave the template stuck on the loading branch.
	const res = reactive({
		data: null as unknown,
		loading: false,
		error: null as Error | null,
		reload: vi.fn(),
		submit: vi.fn(async (values?: unknown, handlers: ResourceHandlers = {}) => {
			const params = opts.makeParams ? opts.makeParams(values) : opts.params
			const validate = handlers.validate || opts.validate
			if (validate && params) {
				const message = await validate(params)
				if (message && typeof message === 'string') {
					const error = new Error(message)
					const handlerFns = [opts.onError, handlers.onError].filter(Boolean)
					if (!handlerFns.length) unhandled.push(error)
					handlerFns.forEach((fn) => fn?.(error))
					return
				}
			}
			submitted.push({
				url: opts.url,
				params: JSON.parse(JSON.stringify(params)),
			})
			if (opts.url === ACCESS_URL) {
				const data = {
					access: true,
					message: '',
					address: addressFixture,
					billing_field_meta: FIELD_META,
				}
				res.data = data
				opts.onSuccess?.(data)
			} else if (opts.url === SUMMARY_URL) {
				res.data = SUMMARY
			}
		}),
	})
	return res
}

vi.mock('frappe-ui', () => ({
	Alert: {
		props: ['title', 'description'],
		template: `<div data-testid="preview-note">{{ description }}</div>`,
	},
	toast: toastMock,
	usePageMeta: vi.fn(),
	createResource: (opts: ResourceOptions) => createResourceMock(opts),
	Breadcrumbs: { template: '<div />' },
	Button: {
		emits: ['click'],
		template: `<button @click="$emit('click')"><slot /></button>`,
	},
	FormControl: {
		props: [
			'modelValue',
			'label',
			'type',
			'required',
			'disabled',
			'placeholder',
			// Declared so a field-level error Billing hands the control is
			// observable here; the real control renders it as InputError.
			'error',
		],
		// As in rc.1, attrs land on the input; input and change emit the value,
		// and a required control marks its input aria-required.
		inheritAttrs: false,
		emits: ['update:modelValue'],
		template: `<span><input
			v-bind="$attrs"
			:data-testid="'fc-' + label"
			:type="type || 'text'"
			:aria-required="required || undefined"
			:value="modelValue"
			@input="$emit('update:modelValue', type === 'checkbox' ? $event.target.checked : $event.target.value)"
			@change="$emit('update:modelValue', type === 'checkbox' ? $event.target.checked : $event.target.value)"
		/><span v-if="error" data-slot="error">{{ error }}</span></span>`,
	},
	Combobox: {
		props: ['modelValue', 'options', 'label', 'required', 'placeholder'],
		emits: ['update:modelValue'],
		template: `<select
			:data-testid="'combobox-' + label"
			:value="modelValue"
			@change="$emit('update:modelValue', $event.target.value)"
		>
			<option v-for="o in options" :key="o.value" :value="o.value">{{ o.label }}</option>
		</select>`,
	},
}))

vi.mock('@framework/ui/telemetry/index', async (importOriginal) => ({
	...(await importOriginal<typeof import('@framework/ui/telemetry/index')>()),
	useTelemetry: () => ({ capture: vi.fn() }),
}))
vi.mock('@/stores/session', () => ({
	sessionStore: () => ({ brand: { favicon: '' } }),
}))
vi.mock('@/components/NotPermitted.vue', () => ({
	default: { template: '<div />' },
}))
vi.mock('@/components/Controls/Link.vue', () => ({
	default: {
		props: ['value', 'doctype', 'label', 'required'],
		emits: ['change'],
		template: `<select
			:data-testid="'link-' + label"
			:value="value"
			@change="$emit('change', $event.target.value)"
		/>`,
	},
}))
vi.mock('@/utils/basePath', () => ({ getLmsRoute: (r: string) => `/lms/${r}` }))

vi.stubGlobal('__', (s: string) => s)

const address = (over: Record<string, unknown> = {}) => ({
	billing_name: 'Channeltech Systems Pvt Ltd',
	address_line1: 'Best Paper Mill Compound',
	address_line2: '',
	city: 'Vapi',
	state: 'Gujarat',
	country: 'India',
	pincode: '396195',
	phone: '9974447180',
	...over,
})

const mountBilling = async (
	over: Record<string, unknown> = {},
	props: { type: string; name: string } = { type: 'batch', name: 'BATCH-01' }
) => {
	addressFixture = address(over)
	const wrapper = mount(Billing, {
		props,
		global: {
			provide: { $user: { data: { name: 'a@b.c' } } },
			mocks: { __: (s: string) => s },
			stubs: { RouterLink: true },
		},
	})
	await flushPromises()
	return wrapper
}

const consent = async (wrapper: VueWrapper) => {
	const box = wrapper
		.findAll('input[type="checkbox"]')
		.find((i) => i.attributes('data-testid')?.includes('consent'))
	if (!box) throw new Error('consent checkbox not rendered')
	await box.setValue(true)
}

const proceed = async (wrapper: VueWrapper) => {
	const button = wrapper
		.findAll('button')
		.find((b) => b.text().includes('Proceed to Payment'))
	if (!button) throw new Error('checkout button not rendered')
	await button.trigger('click')
	await flushPromises()
}

const checkout = () => submitted.find((s) => s.url === PAYMENT_URL)

const checkoutAddress = () => {
	const call = checkout()
	if (!call) throw new Error('checkout was never submitted')
	return call.params.address
}

describe('Billing: India state field', () => {
	beforeEach(() => {
		submitted.length = 0
		unhandled.length = 0
		vi.clearAllMocks()
	})

	it('offers the canonical states as options instead of free text', async () => {
		const wrapper = await mountBilling()
		const select = wrapper.find('[data-testid="combobox-State/Province"]')
		expect(select.exists()).toBe(true)
		expect(wrapper.find('[data-testid="fc-State/Province"]').exists()).toBe(
			false
		)

		const options = select.findAll('option').map((o) => o.text())
		expect(options).toContain('Gujarat')
		// Union territories were missing from the original list, so anyone in one
		// of them could not check out at all.
		expect(options).toEqual(
			expect.arrayContaining([
				'Chandigarh',
				'Puducherry',
				'Ladakh',
				'Lakshadweep',
				'Andaman and Nicobar Islands',
				'Dadra and Nagar Haveli and Daman and Diu',
			])
		)
	})

	it.each([
		// All-caps saved state.
		{ stored: 'GUJARAT', sent: 'Gujarat' },
		// Stray case and whitespace typed elsewhere.
		{ stored: '  tamil nadu ', sent: 'Tamil Nadu' },
		// A union territory.
		{ stored: 'Chandigarh', sent: 'Chandigarh' },
	])('checks out with $stored saved as $sent', async ({ stored, sent }) => {
		const wrapper = await mountBilling({ state: stored })
		await consent(wrapper)
		await proceed(wrapper)

		expect(toastMock.error).not.toHaveBeenCalled()
		expect(checkout()).toBeTruthy()
		expect(checkoutAddress().state).toBe(sent)
	})

	it('still blocks a state that is not a real one', async () => {
		const wrapper = await mountBilling({ state: 'Gujrat' })
		await consent(wrapper)
		await proceed(wrapper)

		expect(checkout()).toBeFalsy()
		expect(toastMock.error).toHaveBeenCalled()
	})

	it('keeps the state as free text outside India', async () => {
		const wrapper = await mountBilling({ country: 'Germany', state: 'Bayern' })
		await consent(wrapper)
		await proceed(wrapper)

		expect(wrapper.find('[data-testid="fc-State/Province"]').exists()).toBe(
			true
		)
		expect(checkout()).toBeTruthy()
		expect(checkoutAddress().state).toBe('Bayern')
	})
})

describe('Billing: checkout validation errors reach the user', () => {
	beforeEach(() => {
		submitted.length = 0
		unhandled.length = 0
		vi.clearAllMocks()
	})

	it('toasts readable text for the missing-consent error', async () => {
		const wrapper = await mountBilling()
		await proceed(wrapper)

		expect(checkout()).toBeFalsy()
		// An unhandled validation rejection would mean no feedback at all.
		expect(unhandled).toHaveLength(0)
		// Passing the Error object straight to toast.error renders an empty toast.
		expect(toastMock.error).toHaveBeenCalledWith(
			'Please provide your consent to proceed with the payment.'
		)
	})

	it('hands the consent error to the checkbox, not just the toast', async () => {
		// The warning used to be a hand-rolled red div beside the control, so it
		// was never tied to the checkbox for assistive tech. FormControl's own
		// error region is, via aria-invalid / aria-errormessage.
		const wrapper = await mountBilling()
		await proceed(wrapper)

		const error = wrapper
			.findAll('[data-slot="error"]')
			.find((node) => node.text().includes('consent'))
		expect(error?.text()).toBe(
			'Please provide your consent to proceed with the payment'
		)
	})

	it('marks the consent box required before any click', async () => {
		const wrapper = await mountBilling()
		const box = wrapper
			.findAll('input[type="checkbox"]')
			.find((i) => i.attributes('data-testid')?.includes('consent'))

		expect(box?.attributes('aria-required')).toBe('true')
	})

	it('clears the consent error once the box is ticked', async () => {
		const wrapper = await mountBilling()
		await proceed(wrapper)
		await consent(wrapper)
		await proceed(wrapper)

		expect(
			wrapper
				.findAll('[data-slot="error"]')
				.some((node) => node.text().includes('consent'))
		).toBe(false)
	})

	it('toasts readable text for an invalid state', async () => {
		const wrapper = await mountBilling({ state: 'Gujrat' })
		await consent(wrapper)
		await proceed(wrapper)

		expect(toastMock.error).toHaveBeenCalledWith(
			expect.stringContaining('state')
		)
	})
})

describe('Billing: coupon field', () => {
	beforeEach(() => {
		submitted.length = 0
		unhandled.length = 0
		vi.clearAllMocks()
	})

	it('sends the typed coupon trimmed and upper-cased', async () => {
		const wrapper = await mountBilling()
		await wrapper
			.find<HTMLInputElement>('input[aria-label="Coupon Code"]')
			.setValue(' save10 ')
		await consent(wrapper)
		await proceed(wrapper)

		expect(checkout()?.params.coupon).toBe('SAVE10')
	})

	it('treats a blank coupon as no coupon', async () => {
		const wrapper = await mountBilling()
		await wrapper
			.find<HTMLInputElement>('input[aria-label="Coupon Code"]')
			.setValue('   ')
		await wrapper
			.findAll('button')
			.find((b) => b.text().includes('Apply'))!
			.trigger('click')

		expect(toastMock.error).toHaveBeenCalledWith('Please enter a coupon code')
	})
})

describe('Billing in student view', () => {
	it('shows the checkout as a preview and enrolls in student view instead of paying', async () => {
		routeQuery.value = { studentView: 'not-enrolled' }
		const wrapper = await mountBilling({}, { type: 'course', name: 'COURSE-1' })
		expect(wrapper.find('[data-testid="preview-note"]').exists()).toBe(true)

		const pay = wrapper
			.findAll('button')
			.find((button) => button.text() === 'Proceed to Payment')!
		await pay.trigger('click')
		expect(pushMock).toHaveBeenCalledWith({
			name: 'CourseDetail',
			params: { courseName: 'COURSE-1' },
			query: { studentView: 1 },
		})
		expect(submitted.some((call) => call.url === PAYMENT_URL)).toBe(false)
		routeQuery.value = {}
	})
})
