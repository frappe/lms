import type { LMSBatch } from '@/types/lms/LMSBatch'
import { hasText, type MissingField } from '@/utils/courseForm'

// Client-side mirror of LMS Batch's mandatory fields (lms_batch.json `reqd`), and the category
// the forms require without the doctype doing so, so batches saved without one still load.
type BatchFields = Pick<
	LMSBatch,
	| 'title'
	| 'category'
	| 'start_date'
	| 'end_date'
	| 'start_time'
	| 'end_time'
	| 'timezone'
	| 'description'
	| 'batch_details'
	| 'paid_batch'
	| 'amount'
	| 'currency'
>

// Nullable so the create form's unset dates and times pass as-is.
interface BatchValidationInput {
	doc: { [K in keyof BatchFields]: BatchFields[K] | null } | null
	instructors: readonly string[]
}

/** Every empty required field, keyed the way the overview rings them. */
export function missingBatchFields(
	input: BatchValidationInput
): MissingField[] {
	const { doc, instructors } = input
	if (!doc) return []
	const required: [string, string, unknown][] = [
		['title', __('title'), doc.title],
		['category', __('category'), doc.category],
		['instructors', __('instructors'), instructors.length ? 'set' : ''],
		['description', __('short description'), doc.description],
		['dates', __('dates'), doc.start_date && doc.end_date],
		['times', __('class times'), doc.start_time && doc.end_time],
		['timezone', __('timezone'), doc.timezone],
		['batch_details', __('batch details'), doc.batch_details],
	]
	if (doc.paid_batch) {
		required.push(['currency', __('currency'), doc.currency])
		required.push(['amount', __('price'), Number(doc.amount) > 0 ? 'set' : ''])
	}
	return required
		.filter(([, , value]) => !hasText(value ? String(value) : ''))
		.map(([key, label]) => ({ key, label }))
}
