import type { LMSCourse } from '@/types/lms/LMSCourse'

// Client-side mirror of LMS Course's mandatory fields (lms_course.json `reqd`), and the category
// the forms require without the doctype doing so, so courses saved without one still load.
interface CourseValidationInput {
	doc: Pick<
		LMSCourse,
		| 'title'
		| 'category'
		| 'description'
		| 'short_introduction'
		| 'paid_course'
		| 'paid_certificate'
		| 'currency'
		| 'course_price'
	> | null
	instructors: readonly string[]
}

/** Text Editor fields save "<p></p>" when empty; an image-only one still counts. */
export function hasText(value: string | null | undefined): boolean {
	if (!value) return false
	return (
		value.replace(/<[^>]*>/g, '').trim().length > 0 || /<img\b/i.test(value)
	)
}

export interface MissingField {
	key: string
	label: string
}

// Every unmet requirement, so the Save tooltip can name them all and each
// inline field can ring itself.
export function missingCourseFields(
	input: CourseValidationInput
): MissingField[] {
	const { doc, instructors } = input
	if (!doc) return []
	const missing: MissingField[] = []
	if (!hasText(doc.title)) missing.push({ key: 'title', label: __('a title') })
	if (!hasText(doc.category)) {
		missing.push({ key: 'category', label: __('a category') })
	}
	if (!hasText(doc.short_introduction)) {
		missing.push({ key: 'short_introduction', label: __('an introduction') })
	}
	if (!hasText(doc.description)) {
		missing.push({ key: 'description', label: __('a description') })
	}
	if (!instructors.length) {
		missing.push({ key: 'instructors', label: __('an instructor') })
	}
	const charges = doc.paid_course || doc.paid_certificate
	if (charges && (!doc.currency || !(Number(doc.course_price) > 0))) {
		missing.push({ key: 'price', label: __('a price') })
	}
	return missing
}

/** "a", "a and b", "a, b and c". */
export function joinLabels(labels: string[]): string {
	if (labels.length < 2) return labels[0] ?? ''
	return __('{0} and {1}').format(
		labels.slice(0, -1).join(', '),
		labels[labels.length - 1]
	)
}

/** The certificate a course offers, as its enrol card names it. */
export function certificateOffer(
	course?: { enable_certification?: unknown; paid_certificate?: unknown } | null
): 'free' | 'paid' | null {
	if (!course?.enable_certification) return null
	return course.paid_certificate ? 'paid' : 'free'
}

/**
 * What the form sends when it saves the course: only what was changed in it since it loaded.
 * Other tabs and the server change the course too (a drafted plan adds its chapters, sets the
 * title and the status; material adds its sources), and the form's copy is older than those. A
 * save of the whole copy wrote the old values back, which took a drafted course's chapters away.
 * The outline is never the form's to save, changed or not.
 */
export function courseFieldsToSave(
	doc: object | null | undefined,
	loaded: object | null | undefined
): Record<string, unknown> {
	const before = (loaded || {}) as Record<string, unknown>
	const fields: Record<string, unknown> = {}
	for (const [key, value] of Object.entries(doc || {})) {
		if (NEVER_SAVED.has(key) || sameValue(value, before[key])) continue
		fields[key] = value
	}
	return fields
}

/**
 * Values the server now holds, put into the form's copy: what another tab saved, or the drafter
 * wrote. They go into the copy the form compares with too, so they do not count as its changes.
 */
export function takeFromServer(
	resource:
		| { doc?: unknown; originalDoc?: unknown }
		| null
		| undefined,
	values: Record<string, unknown>
): void {
	const doc = resource?.doc as Record<string, unknown> | null | undefined
	if (!doc) return
	const original = resource?.originalDoc as Record<string, unknown> | null
	for (const [field, value] of Object.entries(values)) {
		doc[field] = value
		if (original) original[field] = JSON.parse(JSON.stringify(value ?? null))
	}
}

const NEVER_SAVED = new Set(['modified', 'chapters'])

// A switch writes 1 or 0 over the true or false that was loaded.
const isFlag = (value: unknown) =>
	typeof value === 'boolean' || value === 0 || value === 1

function sameValue(now: unknown, before: unknown): boolean {
	if (isFlag(now) && isFlag(before)) return Boolean(now) === Boolean(before)
	return JSON.stringify(now ?? null) === JSON.stringify(before ?? null)
}
