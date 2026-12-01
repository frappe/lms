import { injectCourseForm } from '@/composables/useRecordForm'
import { usePaymentsApp } from '@/composables/usePaymentsApp'
import type { LMSCourse } from '@/types/lms/LMSCourse'

/**
 * What a course sells: its price and its certificate. One owner for the rules,
 * shared by the Overview card and the Settings tab, which edit the same form.
 */
export function useCourseOffer() {
	const { resource, markDirty, isMissing } = injectCourseForm()!
	const { needsPaymentsApp, canSell } = usePaymentsApp()

	function setField(field: keyof LMSCourse, value: unknown): void {
		if (!resource.doc) return
		;(resource.doc as Record<string, unknown>)[field] = value
		markDirty()
	}

	function setPaidCourse(paid: boolean): void {
		const doc = resource.doc
		if (!doc) return
		if (paid && !canSell()) return
		doc.paid_course = paid ? 1 : 0
		// A paid course already charges, so its certificate is free.
		if (paid) doc.paid_certificate = 0
		markDirty()
	}

	/** Selling and evaluating are parts of the certificate, so they go with it. */
	function setCertificate(on: boolean): void {
		const doc = resource.doc
		if (!doc) return
		doc.enable_certification = on ? 1 : 0
		if (!on) {
			doc.paid_certificate = 0
			doc.evaluation = 0
		}
		markDirty()
	}

	function setPaidCertificate(paid: boolean): void {
		if (paid && !canSell()) return
		setField('paid_certificate', paid ? 1 : 0)
	}

	return {
		resource,
		markDirty,
		isMissing,
		needsPaymentsApp,
		setField,
		setPaidCourse,
		setCertificate,
		setPaidCertificate,
	}
}
