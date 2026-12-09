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
 * What the form sends when it saves the course. It sends its whole copy, so anything it does
 * not edit must stay out: `chapters` is the outline, which the Content tab and a drafted plan
 * change on the server. A copy loaded before that would write the old outline back and take
 * the course's chapters away.
 */
export function courseFieldsToSave(
	doc: Record<string, unknown> | null | undefined
): Record<string, unknown> {
	const { modified, chapters, ...fields } = doc || {}
	return fields
}
