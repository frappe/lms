import { toValue, type MaybeRefOrGetter } from 'vue'
import { frappeQuery } from '@/data/sdk'
import type { StudentViewMode } from '@/composables/useStudentView'

const LESSON_METHOD = 'lms.lms.lessons.page.get_lesson'

type Part = MaybeRefOrGetter<string | number | string[]>

/** A lesson by its place in the course; `chapter` and `lesson` are the route's numbers. */
export function lessonQuery(
	course: MaybeRefOrGetter<string>,
	chapter: Part,
	lesson: Part,
	studentView?: MaybeRefOrGetter<StudentViewMode | null | undefined>
) {
	const params = () => ({
		course: toValue(course),
		chapter: Number(toValue(chapter)),
		lesson: Number(toValue(lesson)),
		student_view: toValue(studentView) ?? null,
	})
	return frappeQuery({
		method: LESSON_METHOD,
		params,
		key: () => [LESSON_METHOD, params()],
	})
}

/** `"2-1"` (outline) or `"2.1"` (a lesson's prev/next) as `[chapter, lesson]`. */
export const splitLessonNumber = (number: string) =>
	number.split(/[-.]/) as [string, string]
