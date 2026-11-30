import { createDocumentResource, toast } from 'frappe-ui'
import type { FrappeResourceError } from 'frappe-ui'
import { computed, nextTick, provide, reactive, ref, watch } from 'vue'
import type { Ref } from 'vue'
import { getMetaInfo, updateMetaInfo } from '@/utils'
import { missingCourseFields } from '@/utils/courseForm'
import {
	COURSE_FORM,
	useRequiredRings,
	type RecordForm,
} from '@/composables/useRecordForm'
import { reportAutosaveError, submitResource } from '@/utils/resource'
import { membersWith, withMembers } from '@/utils/people'
import type { LMSCourse } from '@/types/lms/LMSCourse'
import type {
	CourseDetails,
	CourseFormContext,
	CourseFormMeta,
	Resource,
} from '@/types'

const CHECKBOXES: (keyof LMSCourse)[] = [
	'published',
	'upcoming',
	'disable_self_learning',
	'enforce_lesson_completion',
	'paid_course',
	'featured',
	'enable_certification',
	'paid_certificate',
	'evaluation',
]

export interface CourseForm extends CourseFormContext, RecordForm {
	isDirty: Ref<boolean>
	showRequired: Ref<boolean>
	isMissing: (key: string) => boolean
}

/**
 * The course's editable state, shared by the Overview and Options tabs.
 * Loads only once `enabled` is true, so learners never fetch the raw doc.
 */
export function useCourseForm(
	courseName: string,
	course: Resource<CourseDetails | null>,
	enabled: () => boolean
): CourseForm {
	const resource = createDocumentResource({
		doctype: 'LMS Course',
		name: courseName,
		auto: false,
	}) as Resource<LMSCourse | null>

	const isDirty = ref<boolean>(false)
	// The instructors learners see are the Editors in People, which owns them.
	const instructors = computed<string[]>({
		get: () => membersWith(resource.doc?.people, 'Editor'),
		set: (editors) => {
			if (resource.doc)
				resource.doc.people = withMembers(
					resource.doc.people,
					'Editor',
					editors
				)
		},
	})
	const relatedCourses = ref<string[]>([])
	const meta = reactive<CourseFormMeta>({ description: '', keywords: '' })
	// Set while server data is applied, so it does not arm autosave.
	let applyingServerData = false

	const missingFields = computed(() =>
		missingCourseFields({
			doc: resource.doc ?? null,
			instructors: instructors.value,
		})
	)
	const { showRequired, isMissing, previewRequired, checkRequired } =
		useRequiredRings(missingFields)

	watch(enabled, (on) => on && !resource.doc && resource.reload(), {
		immediate: true,
	})

	watch(
		() => resource.doc,
		(doc) => {
			if (!doc) return
			applyingServerData = true
			getMetaInfo('courses', doc.name, meta)
			applyServerData(doc)
			nextTick(() => {
				applyingServerData = false
			})
		}
	)

	function applyServerData(doc: LMSCourse): void {
		relatedCourses.value = (doc.related_courses || [])
			.map((row) => row.course)
			.filter(Boolean) as string[]
		for (const key of CHECKBOXES) {
			;(doc as Record<string, unknown>)[key] = Boolean(doc[key])
		}
	}

	function markDirty(): void {
		if (applyingServerData) return
		isDirty.value = true
	}

	const isSaving = computed<boolean>(() => Boolean(resource.setValue.loading))

	async function submit(): Promise<boolean> {
		if (isSaving.value || !checkRequired()) return false
		return isDirty.value ? updateCourse() : true
	}

	// Whole-doc last-write-wins: a stale `modified` would trip Frappe's
	// timestamp guard after a publish toggle or lesson autosave.
	async function updateCourse(): Promise<boolean> {
		const fields: Record<string, unknown> = { ...resource.doc }
		delete fields.modified
		let saved = false
		await submitResource(
			resource.setValue,
			{
				...fields,
				related_courses: relatedCourses.value.map((c) => ({ course: c })),
			},
			{
				onSuccess() {
					saved = true
					updateMetaInfo('courses', resource.doc?.name, meta)
					toast.success(__('Course updated successfully'))
					isDirty.value = false
					resource.reload()
					course.reload()
				},
				onError(error: FrappeResourceError) {
					reportAutosaveError(error)
				},
			}
		)
		return saved
	}

	function discardChanges(): void {
		isDirty.value = false
		showRequired.value = false
		resource.reload()
		if (resource.doc) getMetaInfo('courses', resource.doc.name, meta)
	}

	const form: CourseForm = {
		resource,
		instructors,
		relatedCourses,
		meta,
		markDirty,
		isDirty,
		showRequired,
		missingFields,
		isMissing,
		previewRequired,
		isSaving,
		submit,
		discardChanges,
	}
	provide(COURSE_FORM, form)
	return form
}
