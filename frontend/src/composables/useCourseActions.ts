import { dialog, toast } from 'frappe-ui'
import { inject, reactive } from 'vue'
import type { InjectionKey } from 'vue'
import { useRouter } from 'vue-router'
import { useTelemetry } from '@framework/ui/telemetry/index'
import { exportCourseAsZip } from '@/utils/exportCourse'
import { resourceErrorMessage } from '@/utils/resource'
import { useFrappePostCall, useFrappeMutation } from '@/data'
import type { CourseRecord, SessionUser } from '@/types'

type PublishResponse = {
	message: { __onload?: { quizzes_without_questions?: string[] } }
}

export interface CourseActions {
	publish: { readonly loading: boolean }
	togglePublish: () => void
	exportCourse: () => void
	deleteCourse: () => void
}

export const COURSE_ACTIONS: InjectionKey<CourseActions> =
	Symbol('courseActions')

/** Publish, export and delete: shared by the header menu and the Options tab. */
export function useCourseActions(course: CourseRecord): CourseActions {
	const router = useRouter()
	const { capture } = useTelemetry()
	const user = inject<SessionUser>('$user')!

	const { call: setValue, loading: publishing } =
		useFrappePostCall<PublishResponse>('frappe.client.set_value')
	const { call: removeCourse } = useFrappePostCall(
		'lms.lms.doctype.lms_course.lms_course.delete_course'
	)

	const setValueMutation = useFrappeMutation({ run: setValue })

	async function togglePublish(): Promise<void> {
		await setValueMutation.run(
			{
				doctype: 'LMS Course',
				name: course.data?.name,
				fieldname: 'published',
				value: course.data?.published ? 0 : 1,
			},
			{
				onSuccess({ message }) {
					const published = !course.data?.published
					capture(published ? 'course_published' : 'course_unpublished', {
						course: course.data?.name,
					})
					toast.success(
						published ? __('Course published') : __('Course unpublished')
					)
					warnEmptyQuizzes(message?.__onload?.quizzes_without_questions)
					course.reload()
				},
				onError(error) {
					toast.error(
						error.messages?.[0] ?? __('Could not update publish status')
					)
				},
			}
		)
	}

	const removeCourseMutation = useFrappeMutation({ run: removeCourse })

	async function remove(): Promise<void> {
		const name = course.data?.name
		if (!name) return
		await removeCourseMutation.run(
			{ course: name },
			{
				onSuccess() {
					toast.success(__('Course deleted successfully'))
					router.push({ name: 'Courses', query: { tab: 'created' } })
				},
				onError(error) {
					toast.error(resourceErrorMessage(error, __('Error')))
				},
			}
		)
	}

	function deleteCourse(): void {
		dialog.confirm({
			title: __('Delete course'),
			message: __(
				'Deleting the course also deletes its chapters, lessons and learner progress. This cannot be undone.'
			),
			actions: [
				{
					label: __('Delete'),
					theme: 'red',
					variant: 'solid',
					onClick({ close }) {
						return remove().finally(close)
					},
				},
			],
		})
	}

	return {
		publish: reactive({ loading: publishing }),
		togglePublish: () => {
			if (!publishing.value) togglePublish()
		},
		exportCourse: () => exportCourseAsZip(course.data?.name),
		deleteCourse,
	}
}

function warnEmptyQuizzes(quizzes: string[] | undefined): void {
	if (!quizzes?.length) return
	toast.warning(
		__('These quizzes have no questions, so learners skip them: {0}').format(
			quizzes.join(', ')
		)
	)
}
