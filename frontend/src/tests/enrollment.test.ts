import { describe, expect, it, test } from 'vitest'
import {
	buildSubmitParams,
	canSubmitPayments,
	exceedsSeats,
	mergeMembers,
	paidKindForCourse,
	parseEmailList,
	emptyAddress,
	emptyOverride,
	effectivePayment,
	missingPaymentDetails,
	enrollOutcome,
	sharedAddress,
} from '@/components/Enrollment/enrollment'
import type {
	BillingAddress,
	EnrollPreviewRow,
	EnrollStatus,
	EnrollTarget,
	PaymentChoice,
	PaymentDefaults,
	PaymentOverride,
} from '@/types'

const row = (member: string, status: EnrollStatus): EnrollPreviewRow => ({
	member,
	full_name: null,
	user_image: null,
	status,
	linkable_payments: [],
})

const defaults: PaymentDefaults = {
	amount: 100,
	currency: 'INR',
	source: 'Offline',
	address: null,
}

const address = (fields: Partial<BillingAddress> = {}): BillingAddress => ({
	...emptyAddress(),
	...fields,
})

const fullAddress = address({
	address_line1: '1 Main St',
	city: 'Pune',
	country: 'India',
})

const override = (
	fields: Partial<Omit<PaymentOverride, 'address'>> = {},
	addressFields?: Partial<BillingAddress>
): PaymentOverride => ({
	...emptyOverride(),
	...fields,
	address: addressFields ? address(addressFields) : null,
})

const courseTarget: EnrollTarget = {
	doctype: 'LMS Course',
	name: 'c1',
	paidKind: 'course',
	priceLabel: null,
}

describe('enrollment helpers', () => {
	test.each([
		{ input: 'a@x.com, b@x.com', out: ['a@x.com', 'b@x.com'] },
		{
			input: 'A@x.com; b@x.com\n a@x.com,,',
			out: ['A@x.com', 'b@x.com'],
		},
		{ input: '  ', out: [] },
	])('parseEmailList($input)', ({ input, out }) =>
		expect(parseEmailList(input)).toEqual(out)
	)

	it('mergeMembers keeps order, skips duplicates and reports overflow past max', () => {
		expect(mergeMembers(['a'], ['b', 'a', 'c'], 2)).toEqual({
			members: ['a', 'b'],
			overflow: 1,
		})
	})

	test.each([
		{ course: { paid_course: 1, paid_certificate: 1 }, kind: 'course' },
		{ course: { paid_course: 0, paid_certificate: 1 }, kind: 'certificate' },
		{ course: {}, kind: null },
	])('paidKindForCourse -> $kind', ({ course, kind }) =>
		expect(paidKindForCourse(course)).toBe(kind)
	)

	test.each([
		{ ready: 3, seats: 3, over: false },
		{ ready: 4, seats: 3, over: true },
		{ ready: 40, seats: null, over: false },
		{ ready: 1, seats: -2, over: true },
	])('exceedsSeats ready=$ready seats=$seats', ({ ready, seats, over }) => {
		const rows = [
			...Array.from({ length: ready }, (_, i) => row(`r${i}`, 'ready')),
			row('e', 'enrolled'),
			row('u', 'upgrade'),
		]
		expect(exceedsSeats(rows, seats)).toBe(over)
	})

	it('enrollOutcome is a success, warning or error toast', () => {
		const err = (member: string) => ({
			member,
			member_name: member.toUpperCase(),
			error: 'Nope',
		})
		expect(
			enrollOutcome({
				added: ['a', 'b'],
				upgraded: ['c'],
				emails: [],
				errors: [],
			})
		).toEqual({
			type: 'success',
			message: '2 students enrolled, 1 student upgraded to certificate',
			description: '',
		})
		expect(
			enrollOutcome({
				added: ['a'],
				upgraded: [],
				emails: ['e@x.com', 'f@x.com'],
				errors: [],
			})
		).toEqual({
			type: 'success',
			message: '1 student enrolled, 2 email addresses processed',
			description:
				'Students with an account at these addresses are enrolled, unless the batch or course refused them. Check the student list.',
		})
		expect(
			enrollOutcome({
				added: ['a'],
				upgraded: [],
				emails: [],
				errors: [err('z')],
			})
		).toEqual({
			type: 'warning',
			message: '1 student enrolled, 1 student could not be enrolled',
			description: 'Z: Nope',
		})
		expect(
			enrollOutcome({
				added: [],
				upgraded: [],
				emails: [],
				errors: [err('y'), err('z'), err('x')],
			})
		).toEqual({
			type: 'error',
			message: '3 students could not be enrolled',
			description: 'Y: Nope, and 2 more',
		})
	})

	it('buildSubmitParams sends no payment arguments when the switch is off', () => {
		const choices = {
			'a@x.com': { mode: 'link', payment: 'P1' } as PaymentChoice,
		}
		expect(
			buildSubmitParams(courseTarget, ['a@x.com'], false, defaults, choices, {})
		).toEqual({
			course: 'c1',
			members: '["a@x.com"]',
			purchased_certificate: false,
		})
		expect(
			buildSubmitParams(
				{
					doctype: 'LMS Batch',
					name: 'b1',
					paidKind: 'batch',
					priceLabel: null,
				},
				['a@x.com'],
				false,
				defaults,
				choices,
				{}
			)
		).toEqual({ batch: 'b1', members: '["a@x.com"]' })
	})

	it('buildSubmitParams sends linked payments only for link choices with a payment', () => {
		const choices: Record<string, PaymentChoice> = {
			'a@x.com': { mode: 'link', payment: 'P1' },
			'b@x.com': { mode: 'link', payment: null },
			'c@x.com': { mode: 'create' },
		}
		const members = ['a@x.com', 'b@x.com', 'c@x.com']
		const params = buildSubmitParams(
			{ ...courseTarget, paidKind: 'certificate' },
			members,
			true,
			defaults,
			choices,
			{}
		)
		expect(params.purchased_certificate).toBe(true)
		expect(JSON.parse(params.payment_details as string)).toEqual({
			amount: 100,
			currency: 'INR',
			source: 'Offline',
		})
		expect(JSON.parse(params.linked_payments as string)).toEqual({
			'a@x.com': 'P1',
		})
		const batch = buildSubmitParams(
			{ doctype: 'LMS Batch', name: 'b1', paidKind: 'batch', priceLabel: null },
			members,
			true,
			defaults,
			choices,
			{}
		)
		expect(batch.batch).toBe('b1')
		expect('course' in batch).toBe(false)
		expect('purchased_certificate' in batch).toBe(false)
	})

	test.each([
		{ label: 'complete', d: defaults, c: {}, ok: true },
		{
			label: 'null amount',
			d: { ...defaults, amount: null },
			c: {},
			ok: false,
		},
		{
			label: 'missing source',
			d: { ...defaults, source: null },
			c: {},
			ok: true,
		},
		{
			label: 'link without payment',
			d: defaults,
			c: { 'a@x.com': { mode: 'link', payment: null } },
			ok: false,
		},
		{
			label: 'all linked without source',
			d: { ...defaults, amount: null, source: null },
			c: { 'a@x.com': { mode: 'link', payment: 'P1' } },
			ok: true,
		},
	] as {
		label: string
		d: PaymentDefaults
		c: Record<string, PaymentChoice>
		ok: boolean
	}[])('canSubmitPayments $label', ({ d, c, ok }) =>
		expect(
			canSubmitPayments({ ...d, address: fullAddress }, ['a@x.com'], c, {})
		).toBe(ok)
	)
})

describe('per-student payment details', () => {
	it('effectivePayment prefers the student value over the common one', () => {
		expect(
			effectivePayment(
				{ ...defaults, address: fullAddress },
				override({ amount: 50, source: 'Referral' })
			)
		).toEqual({
			amount: 50,
			currency: 'INR',
			source: 'Referral',
			address: fullAddress,
		})
		expect(effectivePayment(defaults, null)).toEqual(defaults)
	})

	it('missingPaymentDetails names the payment fields and the address', () => {
		const addressed = { ...defaults, address: fullAddress }
		expect(missingPaymentDetails(addressed, null)).toEqual([])
		expect(
			missingPaymentDetails({ ...addressed, amount: null, source: null }, null)
		).toEqual(['Amount'])
		expect(missingPaymentDetails(defaults, null)).toEqual(['Billing address'])
		expect(missingPaymentDetails(defaults, null, false)).toEqual([])
		expect(missingPaymentDetails(defaults, override({}, fullAddress))).toEqual(
			[]
		)
		const partial = { ...defaults, address: address({ city: 'Pune' }) }
		expect(missingPaymentDetails(partial, null)).toEqual([
			'Address line 1',
			'Country',
		])
		expect(missingPaymentDetails(partial, null, false)).toEqual([
			'Address line 1',
			'Country',
		])
		expect(missingPaymentDetails(partial, override({}, {}))).toEqual([
			'Billing address',
		])
		expect(
			missingPaymentDetails(
				{ ...defaults, address: address({ phone: '9' }) },
				null
			)
		).toEqual(['Address line 1', 'City', 'Country'])
		expect(
			missingPaymentDetails(
				{ ...defaults, address: { name: 'ADDR-1', summary: '' } },
				null
			)
		).toEqual([])
	})

	it('buildSubmitParams sends the common address and only overridden student fields', () => {
		const params = buildSubmitParams(
			courseTarget,
			['a@x.com', 'b@x.com', 'c@x.com'],
			true,
			{ ...defaults, address: address({ ...fullAddress, state: '' }) },
			{ 'c@x.com': { mode: 'link', payment: 'P1' } },
			{
				'a@x.com': override(
					{ amount: 0, billing_name: 'Acme Ltd' },
					{ city: 'Delhi' }
				),
				'b@x.com': emptyOverride(),
				'c@x.com': override({ amount: 5 }),
			}
		)
		expect(JSON.parse(params.payment_details as string)).toEqual({
			amount: 100,
			currency: 'INR',
			source: 'Offline',
			address: { address_line1: '1 Main St', city: 'Pune', country: 'India' },
		})
		expect(JSON.parse(params.member_payment_details as string)).toEqual({
			'a@x.com': {
				amount: 0,
				billing_name: 'Acme Ltd',
				address: { city: 'Delhi' },
			},
		})
	})

	it('buildSubmitParams sends a saved address by its name', () => {
		const saved = { name: 'ADDR-1', summary: '1 Main St, Pune' }
		const params = buildSubmitParams(
			courseTarget,
			['a@x.com', 'b@x.com'],
			true,
			{ ...defaults, address: saved },
			{},
			{
				'a@x.com': {
					...emptyOverride(),
					address: { name: 'ADDR-2', summary: '' },
				},
			}
		)
		expect(JSON.parse(params.payment_details as string).address).toBe('ADDR-1')
		expect(JSON.parse(params.member_payment_details as string)).toEqual({
			'a@x.com': { address: 'ADDR-2' },
		})
	})

	test.each([
		{ label: 'no address', d: defaults, o: {}, ok: false },
		{
			label: 'complete common address',
			d: { ...defaults, address: fullAddress },
			o: {},
			ok: true,
		},
		{
			label: 'student own address beside a partial common one',
			d: { ...defaults, address: address({ city: 'Pune' }) },
			o: { 'a@x.com': override({}, fullAddress) },
			ok: false,
		},
		{
			label: 'student opts out of the common address',
			d: { ...defaults, address: fullAddress },
			o: { 'a@x.com': override({}, {}) },
			ok: false,
		},
		{
			label: 'student address with no common address',
			d: defaults,
			o: { 'a@x.com': override({}, fullAddress) },
			ok: true,
		},
		{
			label: 'student amount fixes a missing common amount',
			d: { ...defaults, amount: null },
			o: { 'a@x.com': override({ amount: 10 }) },
			ok: false,
		},
	] as {
		label: string
		d: PaymentDefaults
		o: Record<string, PaymentOverride>
		ok: boolean
	}[])('canSubmitPayments with $label', ({ d, o, ok }) =>
		expect(canSubmitPayments(d, ['a@x.com'], {}, o)).toBe(ok)
	)

	it('canSubmitPayments needs an address for every student paying anew', () => {
		const own = { 'a@x.com': override({}, fullAddress) }
		const both = ['a@x.com', 'b@x.com']
		expect(canSubmitPayments(defaults, both, {}, own)).toBe(false)
		expect(
			canSubmitPayments(
				defaults,
				both,
				{ 'b@x.com': { mode: 'link', payment: 'P1' } },
				own
			)
		).toBe(true)
	})
})

describe('group field state', () => {
	const typed = (city: string): BillingAddress => ({
		...emptyAddress(),
		address_line1: '1 Main St',
		city,
		country: 'India',
	})
	const saved = (name: string) => ({ name, summary: name })

	it('sharedAddress gives the one address a group shares', () => {
		expect(sharedAddress([])).toEqual({ address: null, differs: false })
		expect(sharedAddress([null, null])).toEqual({
			address: null,
			differs: false,
		})
		expect(sharedAddress([typed('Pune'), typed('Pune')])).toEqual({
			address: typed('Pune'),
			differs: false,
		})
		expect(sharedAddress([saved('A'), saved('A')])).toEqual({
			address: saved('A'),
			differs: false,
		})
		expect(sharedAddress([emptyAddress(), null])).toEqual({
			address: emptyAddress(),
			differs: false,
		})
	})

	it.each([
		['typed fields', [typed('Pune'), typed('Goa')]],
		['an address against none', [typed('Pune'), null]],
		['a linked address against a typed one', [saved('A'), typed('Pune')]],
	])('sharedAddress tells apart %s', (_, addresses) => {
		expect(sharedAddress(addresses)).toEqual({ address: null, differs: true })
	})
})
