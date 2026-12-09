import { describe, expect, it, vi } from 'vitest'
import { reactive } from 'vue'
import type { LMSCourse } from '@/types/lms/LMSCourse'
import { withSetup } from './helpers/withSetup'

const { form, payments } = vi.hoisted(() => ({
	form: { value: null as unknown },
	payments: { canSell: true },
}))
vi.mock('@/composables/useRecordForm', () => ({
	injectCourseForm: () => form.value,
}))
vi.mock('@/composables/usePaymentsApp', () => ({
	usePaymentsApp: () => ({
		needsPaymentsApp: false,
		canSell: () => payments.canSell,
	}),
}))

import { useCourseOffer } from '@/composables/useCourseOffer'
import { certificateOffer } from '@/utils/courseForm'

function offerOn(stored: Partial<LMSCourse>, isModerator = false) {
	const resource = reactive({
		doc: { ...stored } as LMSCourse,
		originalDoc: { ...stored } as LMSCourse,
	})
	const markDirty = vi.fn()
	form.value = { resource, evaluator: null, markDirty, isMissing: null }
	const offer = withSetup(useCourseOffer, {
		$user: { data: { is_moderator: isModerator } },
	})
	return { offer, doc: resource.doc, markDirty }
}

const PAID_CERTIFICATE = {
	enable_certification: 1,
	paid_certificate: 1,
} as const

describe('useCourseOffer', () => {
	it.each([
		[false, true],
		[true, false],
	])(
		'locks a stored paid certificate for a non-Moderator (moderator %s: locked %s)',
		(isModerator, locked) => {
			const { offer, doc } = offerOn(PAID_CERTIFICATE, isModerator)
			expect(offer.isModerator.value).toBe(isModerator)
			expect(offer.isCertificateLocked.value).toBe(locked)
			offer.setCertificate(false)
			expect(doc.paid_certificate).toBe(locked ? 1 : 0)
		}
	)

	it('lets an instructor turn a free certificate off', () => {
		const { offer, doc } = offerOn({ enable_certification: 1 })
		offer.setCertificate(false)
		expect(doc.enable_certification).toBe(0)
	})

	it('frees the certificate of a paid course, and gives it back when unpaid', () => {
		const { offer, doc, markDirty } = offerOn(PAID_CERTIFICATE, true)
		offer.setPaidCourse(true)
		expect([doc.paid_course, doc.paid_certificate]).toEqual([1, 0])
		offer.setPaidCourse(false)
		expect([doc.paid_course, doc.paid_certificate]).toEqual([0, 1])
		expect(markDirty).toHaveBeenCalledTimes(2)
	})

	it('puts evaluation back with the certificate it was cleared with', () => {
		const { offer, doc } = offerOn(
			{ enable_certification: 1, evaluation: 1, paid_course: 1 },
			true
		)
		offer.setCertificate(false)
		expect(doc.evaluation).toBe(0)
		offer.setCertificate(true)
		expect([doc.enable_certification, doc.evaluation]).toEqual([1, 1])
	})

	it('sells nothing without a payments app', () => {
		payments.canSell = false
		const { offer, doc } = offerOn({ enable_certification: 1 }, true)
		offer.setPaidCourse(true)
		offer.setPaidCertificate(true)
		expect([doc.paid_course, doc.paid_certificate]).toEqual([
			undefined,
			undefined,
		])
		payments.canSell = true
	})

	it('starts evaluation in the viewer timezone', () => {
		const { offer, doc } = offerOn({ enable_certification: 1 })
		offer.setField('evaluation', 1)
		expect(doc.timezone).toBe(Intl.DateTimeFormat().resolvedOptions().timeZone)
	})

	it.each([
		[{}, null],
		[{ enable_certification: 1 }, 'free'],
		[{ enable_certification: 1, paid_certificate: 1 }, 'paid'],
		[{ paid_certificate: 1 }, null],
	])('names the certificate of %o as %s', (course, offer) => {
		expect(certificateOffer(course)).toBe(offer)
	})
})
