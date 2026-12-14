import { toValue, type MaybeRefOrGetter } from 'vue'
import { frappeQuery } from '@/data/sdk'
import type { StudentViewMode } from '@/composables/useStudentView'

export const OUTLINE_METHOD =
	'lms.lms.doctype.course_chapter.course_chapter.get_course_outline'
const DETAILS_METHOD =
	'lms.lms.doctype.lms_course.lms_course.get_course_details'

type Name = MaybeRefOrGetter<string | null | undefined>
type View = MaybeRefOrGetter<StudentViewMode | null | undefined>

/** The course page's course, as the viewer (or the previewed learner) sees it. */
export function courseDetailsQuery(course: Name, studentView?: View) {
	const params = () => ({
		course: toValue(course) ?? '',
		student_view: toValue(studentView) ?? null,
	})
	return frappeQuery({
		method: DETAILS_METHOD,
		params,
		key: () => [DETAILS_METHOD, params()],
		enabled: () => Boolean(toValue(course)),
	})
}

/**
 * Chapters and lessons, with the viewer's own completion when `progress`.
 * One param shape for every caller, so the course page, the lesson page and
 * the sidebar read one cache entry. Persisted: it is the viewer's own data,
 * and the stored copy is dropped on logout or for another user.
 */
export function courseOutlineQuery(
	course: Name,
	options: { progress?: MaybeRefOrGetter<boolean>; studentView?: View } = {}
) {
	const params = () => ({
		course: toValue(course) ?? '',
		progress: Boolean(toValue(options.progress)),
		student_view: toValue(options.studentView) ?? null,
	})
	return frappeQuery({
		method: OUTLINE_METHOD,
		params,
		key: () => [OUTLINE_METHOD, params()],
		enabled: () => Boolean(toValue(course)),
		persist: true,
	})
}
