import { computed, inject } from 'vue'
import { injectCourseForm } from '@/composables/useRecordForm'
import { usePaymentsApp } from '@/composables/usePaymentsApp'
import type { SessionUser } from '@/types'
import type { LMSCourse } from '@/types/lms/LMSCourse'

type Fields = Record<string, unknown>

// What a switch cleared, per loaded doc, so switching it back (from any tab) puts it back and
// the form reads saved again. A reload brings a new doc, and so an empty record.
const clearedByDoc = new WeakMap<LMSCourse, Fields>()

function clearedFor(doc: LMSCourse): Fields {
	let cleared = clearedByDoc.get(doc)
	if (!cleared) clearedByDoc.set(doc, (cleared = {}))
	return cleared
}

function clear(doc: LMSCourse, fields: (keyof LMSCourse)[]): void {
	const cleared = clearedFor(doc)
	for (const field of fields) {
		if (doc[field]) cleared[field] = doc[field]
		;(doc as unknown as Fields)[field] = 0
	}
}

function restore(doc: LMSCourse, fields: (keyof LMSCourse)[]): void {
	const cleared = clearedFor(doc)
	for (const field of fields) {
		if (!(field in cleared)) continue
		;(doc as unknown as Fields)[field] = cleared[field]
		delete cleared[field]
	}
}

/**
 * What a course sells: its price and its certificate. One owner for the rules,
 * shared by the Overview card and the Settings tab, which edit the same form.
 */
export function useCourseOffer() {
	const { resource, evaluator, markDirty, isMissing } = injectCourseForm()!
	const { needsPaymentsApp, canSell } = usePaymentsApp()
	const user = inject<SessionUser>('$user')
	const isModerator = computed(() => Boolean(user?.data?.is_moderator))
	// Switching a stored paid certificate changes what is sold, so only a Moderator may.
	const isCertificateLocked = computed(
		() =>
			!user?.data?.is_moderator &&
			Boolean(
				(resource as { originalDoc?: LMSCourse | null }).originalDoc
					?.paid_certificate
			)
	)
	function setField(field: keyof LMSCourse, value: unknown): void {
		if (!resource.doc) return
		const doc = resource.doc
		;(doc as Record<string, unknown>)[field] = value
		// Evaluation slots are shown in it, so evaluation starts with one, as a batch does.
		if (field === 'evaluation' && value && !doc.timezone)
			doc.timezone = Intl.DateTimeFormat().resolvedOptions().timeZone
		markDirty()
	}

	function setPaidCourse(paid: boolean): void {
		const doc = resource.doc
		if (!doc) return
		if (paid && !canSell()) return
		doc.paid_course = paid ? 1 : 0
		// A paid course already charges, so its certificate is free.
		if (paid) clear(doc, ['paid_certificate'])
		else if (doc.enable_certification) restore(doc, ['paid_certificate'])
		markDirty()
	}

	/** Selling and evaluating are parts of the certificate, so they go with it. */
	function setCertificate(on: boolean): void {
		const doc = resource.doc
		if (!doc || isCertificateLocked.value) return
		doc.enable_certification = on ? 1 : 0
		if (!on) clear(doc, ['paid_certificate', 'evaluation'])
		else
			restore(
				doc,
				doc.paid_course ? ['evaluation'] : ['paid_certificate', 'evaluation']
			)
		markDirty()
	}

	function setPaidCertificate(paid: boolean): void {
		if (paid && !canSell()) return
		setField('paid_certificate', paid ? 1 : 0)
	}

	return {
		resource,
		evaluator,
		markDirty,
		isMissing,
		needsPaymentsApp,
		setField,
		setPaidCourse,
		setCertificate,
		setPaidCertificate,
		isCertificateLocked,
		isModerator,
	}
}
