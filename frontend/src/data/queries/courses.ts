import { toValue, type MaybeRefOrGetter } from 'vue'
import { frappeQuery, type useFrappeCache } from '@/data/sdk'
import type { StudentViewMode } from '@/composables/useStudentView'
import type { OutlineChapter } from '@/types'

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

type Cache = ReturnType<typeof useFrappeCache>
type OutlineBody = { message: OutlineChapter[] } | undefined
type DetailsBody = { message: Record<string, any> } | undefined

/** What `update_lesson_progress` carries: the lesson completed and the course's new progress. */
export interface LessonCompletion {
	course: string
	lesson: string
	progress: number
}

const markComplete = (body: OutlineBody, lesson: string): OutlineBody =>
	body && {
		message: body.message.map((chapter) => ({
			...chapter,
			lessons: chapter.lessons?.map((row) =>
				row.name === lesson ? { ...row, is_complete: true } : row
			),
		})),
	}

const hasLockedLesson = (body: OutlineBody) =>
	Boolean(
		body?.message.some((chapter) => chapter.lessons?.some((row) => row.locked))
	)

/**
 * Applies a completion to the cached reads of the viewer's own course instead
 * of refetching them. A completion can only unlock lessons, and which ones is
 * the server's rule, so only an outline that has a locked lesson is refetched.
 */
export function applyLessonCompletion(cache: Cache, event: LessonCompletion) {
	const own = { course: event.course, student_view: null }
	const outlines = cache.getKeys([OUTLINE_METHOD, { ...own, progress: true }])
	for (const key of outlines) {
		cache.setData<OutlineBody>(key, (old) => markComplete(old, event.lesson))
		if (hasLockedLesson(cache.getData(key)))
			void cache.invalidate(key, { exact: true })
	}
	for (const key of cache.getKeys([DETAILS_METHOD, own])) {
		cache.setData<DetailsBody>(key, (old) =>
			old?.message.membership
				? {
						message: {
							...old.message,
							membership: {
								...old.message.membership,
								progress: event.progress,
							},
						},
				  }
				: old
		)
	}
}
