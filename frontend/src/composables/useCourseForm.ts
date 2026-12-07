import { createDocumentResource, toast } from 'frappe-ui'
import type { FrappeResourceError } from 'frappe-ui'
import { computed, nextTick, provide, reactive, ref, watch } from 'vue'
import type { Ref } from 'vue'
import { getMetaInfo, updateMetaInfo } from '@/utils'
import { courseFieldsToSave, missingCourseFields } from '@/utils/courseForm'
import { usernamesOf } from '@/utils/instructors'
import { missingCourseFields } from '@/utils/courseForm'
import {
	COURSE_FORM,
	useRequiredRings,
	type RecordForm,
} from '@/composables/useRecordForm'
import { reportAutosaveError, submitResource } from '@/utils/resource'
import { editorsOf } from '@/utils/people'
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
	isDirty: Readonly<Ref<boolean>>
	showRequired: Ref<boolean>
	isMissing: (key: string) => boolean
	/** Keep the unsaved edits for the course under its new name, and leave this copy clean. */
	setAside: (name: string) => void
}

// Edits made while a course was renamed, kept for the page that opens it under the new name.
const editsKey = (name: string) => `lms-course-edits:${name}`
interface SetAside {
	fields: Record<string, unknown>
	relatedCourses: string[]
	meta: CourseFormMeta
}
function takeSetAside(name: string): SetAside | null {
	try {
		const kept = sessionStorage.getItem(editsKey(name))
		sessionStorage.removeItem(editsKey(name))
		return kept ? JSON.parse(kept) : null
	} catch {
		return null
	}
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

	const instructors = editorsOf(() => resource.doc)
	const relatedCourses = ref<string[]>([])
	const meta = reactive<CourseFormMeta>({ description: '', keywords: '' })
	// Dirty only while the form differs from what was loaded or saved, so an edit put back is clean.
	const edited = ref<boolean>(false)
	const savedState = ref<string>('')
	const savedMeta = ref<string>('')
	// Switches write 1/0 over the loaded booleans, so checkboxes compare by truth.
	const currentState = computed(() => {
		const doc: Record<string, unknown> = { ...resource.doc }
		for (const key of CHECKBOXES) doc[key] = Boolean(doc[key])
		return JSON.stringify([doc, relatedCourses.value])
	})
	const isDirty = computed<boolean>(
		() =>
			edited.value &&
			(currentState.value !== savedState.value ||
				JSON.stringify(meta) !== savedMeta.value)
	)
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

	// A copy the browser kept from an earlier visit fills the form at once, and is not what the
	// server holds now. The form loads until the server has answered, so a save has that to
	// compare with and does not send the old copy whole.
	const fromServer = () =>
		Boolean((resource as { originalDoc?: object | null }).originalDoc)
	watch(enabled, (on) => on && !fromServer() && resource.reload(), {
		immediate: true,
	})

	watch(
		() => resource.doc,
		(doc) => {
			if (!doc) return
			applyingServerData = true
			edited.value = false
			const kept = takeSetAside(doc.name)
			loadMeta(doc.name, kept?.meta)
			applyServerData(doc)
			savedState.value = currentState.value
			nextTick(() => {
				applyingServerData = false
				// Unsaved edits from before the course was renamed come back as unsaved edits.
				if (!kept) return
				Object.assign(doc, kept.fields)
				relatedCourses.value = kept.relatedCourses
				edited.value = true
			})
		}
	)

	// By username, from the course details: the doc's rows hold user IDs, which
	// are emails on older sites, and only Moderators may read them.
	watch(
		() => course.data?.instructors,
		(rows) => {
			if (!isDirty.value) instructors.value = usernamesOf(rows)
		},
		{ immediate: true }
	)

	function applyServerData(doc: LMSCourse): void {
		relatedCourses.value = (doc.related_courses || [])
			.map((row) => row.course)
			.filter(Boolean) as string[]
		for (const key of CHECKBOXES) {
			;(doc as Record<string, unknown>)[key] = Boolean(doc[key])
		}
	}

	function loadMeta(name: string, kept?: CourseFormMeta): void {
		getMetaInfo('courses', name, meta).then(() => {
			savedMeta.value = JSON.stringify(meta)
			if (kept) Object.assign(meta, kept)
		})
	}

	function setAside(name: string): void {
		const kept: SetAside = {
			fields: courseFieldsToSave(
				resource.doc,
				(resource as { originalDoc?: object | null }).originalDoc
			),
			relatedCourses: relatedCourses.value,
			meta: { ...meta },
		}
		try {
			sessionStorage.setItem(editsKey(name), JSON.stringify(kept))
		} catch {
			// Without storage the edits stay on this page, which asks before it is left.
			return
		}
		edited.value = false
	}

	function markDirty(): void {
		if (applyingServerData) return
		edited.value = true
	}

	const isSaving = computed<boolean>(() => Boolean(resource.setValue.loading))

	async function submit(): Promise<boolean> {
		if (isSaving.value || stillLoading() || !checkRequired()) return false
		return isDirty.value ? updateCourse() : true
	}

	// Until the server has answered, the form shows the browser's copy and a save would send all
	// of it. The load replaces that copy when it lands, so the save waits for it.
	function stillLoading(): boolean {
		if (fromServer()) return false
		toast.warning(__('Still loading this course. Save again in a moment.'))
		return true
	}

	// Last write wins for the fields the form changed: a stale `modified` would trip Frappe's
	// timestamp guard after a publish toggle or lesson autosave.
	async function updateCourse(): Promise<boolean> {
		// frappe-ui keeps `originalDoc` as the server last sent it: it is not touched by edits, by a
		// save that failed, or by opening the page again with the same cached copy.
		const fields = courseFieldsToSave(
			resource.doc,
			(resource as { originalDoc?: object | null }).originalDoc
		)
		// Instructors are saved by username, below.
		delete fields.instructors
		let saved = false
		await submitResource(
			resource.setValue,
			{
				...fields,
				instructor_usernames: instructors.value,
				related_courses: relatedCourses.value.map((c) => ({ course: c })),
			},
			{
				onSuccess() {
					saved = true
					updateMetaInfo('courses', resource.doc?.name, meta)
					toast.success(__('Course updated successfully'))
					savedMeta.value = JSON.stringify(meta)
					edited.value = false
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
		edited.value = false
		instructors.value = usernamesOf(course.data?.instructors)
		showRequired.value = false
		resource.reload()
		if (resource.doc) loadMeta(resource.doc.name)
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
		setAside,
	}
	provide(COURSE_FORM, form)
	return form
}
