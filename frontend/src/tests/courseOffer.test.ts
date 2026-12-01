// @vitest-environment node
// A course's price and certificate switches: a paid course can't also sell its
// certificate, and selling or evaluating a certificate goes with the certificate.
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { reactive } from 'vue'

const { form, settings } = vi.hoisted(() => ({
	form: { resource: { doc: null as Record<string, number> | null } },
	settings: { data: { is_payments_app_installed: 1 } },
}))
const markDirty = vi.fn()

vi.mock('@/composables/useRecordForm', () => ({
	injectCourseForm: () => ({
		resource: form.resource,
		markDirty,
		isMissing: () => false,
	}),
}))
vi.mock('@/stores/settings', () => ({ useSettings: () => ({ settings }) }))

import { useCourseOffer } from '@/composables/useCourseOffer'

const CERTIFIED = {
	paid_course: 0,
	enable_certification: 1,
	paid_certificate: 1,
	evaluation: 1,
}

beforeEach(() => {
	form.resource.doc = reactive({ ...CERTIFIED })
	settings.data.is_payments_app_installed = 1
	markDirty.mockClear()
})

describe('setPaidCourse', () => {
	it('makes the certificate free when the course is paid', () => {
		useCourseOffer().setPaidCourse(true)
		expect(form.resource.doc).toEqual({
			...CERTIFIED,
			paid_course: 1,
			paid_certificate: 0,
		})
		expect(markDirty).toHaveBeenCalledOnce()
	})

	it('turns the course free without touching the certificate', () => {
		form.resource.doc!.paid_course = 1
		form.resource.doc!.paid_certificate = 0
		useCourseOffer().setPaidCourse(false)
		expect(form.resource.doc).toMatchObject({
			paid_course: 0,
			enable_certification: 1,
			evaluation: 1,
		})
	})

	it('changes nothing and asks for the Payments app while it is missing', () => {
		settings.data.is_payments_app_installed = 0
		const offer = useCourseOffer()
		offer.setPaidCourse(true)
		expect(form.resource.doc).toEqual(CERTIFIED)
		expect(offer.needsPaymentsApp.value).toBe(true)
		expect(markDirty).not.toHaveBeenCalled()
	})
})

describe('setCertificate', () => {
	it('clears selling and evaluating when the certificate is turned off', () => {
		useCourseOffer().setCertificate(false)
		expect(form.resource.doc).toEqual({
			paid_course: 0,
			enable_certification: 0,
			paid_certificate: 0,
			evaluation: 0,
		})
		expect(markDirty).toHaveBeenCalledOnce()
	})

	it('turns the certificate on without selling or evaluating it', () => {
		form.resource.doc = reactive({
			paid_course: 0,
			enable_certification: 0,
			paid_certificate: 0,
			evaluation: 0,
		})
		useCourseOffer().setCertificate(true)
		expect(form.resource.doc).toEqual({
			paid_course: 0,
			enable_certification: 1,
			paid_certificate: 0,
			evaluation: 0,
		})
	})
})

describe('setPaidCertificate', () => {
	it('sells the certificate when the Payments app is there', () => {
		form.resource.doc!.paid_certificate = 0
		useCourseOffer().setPaidCertificate(true)
		expect(form.resource.doc!.paid_certificate).toBe(1)
		expect(markDirty).toHaveBeenCalledOnce()
	})

	it('does not sell it while the Payments app is missing', () => {
		settings.data.is_payments_app_installed = 0
		form.resource.doc!.paid_certificate = 0
		const offer = useCourseOffer()
		offer.setPaidCertificate(true)
		expect(form.resource.doc!.paid_certificate).toBe(0)
		expect(offer.needsPaymentsApp.value).toBe(true)
	})

	it('can still stop selling it while the Payments app is missing', () => {
		settings.data.is_payments_app_installed = 0
		useCourseOffer().setPaidCertificate(false)
		expect(form.resource.doc!.paid_certificate).toBe(0)
	})
})

it('does nothing before the course has loaded', () => {
	form.resource.doc = null
	const offer = useCourseOffer()
	offer.setPaidCourse(true)
	offer.setCertificate(false)
	offer.setPaidCertificate(true)
	expect(markDirty).not.toHaveBeenCalled()
})
