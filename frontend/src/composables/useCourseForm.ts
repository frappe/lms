import { toast } from 'frappe-ui'
import { computed, nextTick, provide, reactive, ref, watch } from 'vue'
import type { Ref } from 'vue'
import { getMetaInfo, updateMetaInfo } from '@/utils'
import { courseFieldsToSave, missingCourseFields } from '@/utils/courseForm'
import {
	COURSE_FORM,
	useRequiredRings,
	type RecordForm,
} from '@/composables/useRecordForm'
import { reportAutosaveError, submitResource } from '@/utils/resource'
import { editorsOf } from '@/utils/people'
import { useFrappeGetDoc, useFrappePostCall } from '@/data'
import type { FrappeDoc } from '@/data'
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
	// Loaded once enabled and kept after: the form edits a copy, not the shared cache entry.
	const wanted = ref<boolean>(false)
	watch(
		enabled,
		(on) => {
			if (on) wanted.value = true
		},
		{ immediate: true }
	)
	const docCall = useFrappeGetDoc<LMSCourse>(
		'LMS Course',
		() => (wanted.value ? courseName : null),
		undefined,
		{ persist: true }
	)
	const { call: setValue, loading: saving } = useFrappePostCall<{
		message: FrappeDoc<LMSCourse>
	}>('frappe.client.set_value')
	// `originalDoc` is what the server last sent; it stays null while the browser's copy shows.
	const resource = reactive({
		doc: null as LMSCourse | null,
		originalDoc: null as LMSCourse | null,
		reload: () => docCall.mutate(),
		setValue: { loading: saving },
	})
	const clone = (doc: object): LMSCourse => JSON.parse(JSON.stringify(doc))
	const takeServerDoc = (doc: LMSCourse): void => {
		resource.doc = clone(doc)
		resource.originalDoc = clone(doc)
	}
	const instructors = editorsOf(() => resource.doc)
	const evaluator = ref<string>('')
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
	const fromServer = () => Boolean(resource.originalDoc)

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

	// After the watch above, so a copy already cached at setup is applied through it too.
	watch(
		docCall.data,
		(doc) => {
			if (!doc) return
			if (docCall.isValidating.value && !resource.originalDoc)
				resource.doc = clone(doc)
			else takeServerDoc(doc)
		},
		{ immediate: true }
	)
	watch(docCall.isValidating, (validating) => {
		const doc = docCall.data.value
		if (!validating && doc && !docCall.error.value) takeServerDoc(doc)
	})

	// By username, for display: the doc's evaluator is a user ID only Moderators read.
	watch(
		() => course.data?.evaluator,
		(person) => {
			evaluator.value = person?.username || ''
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

	const isSaving = computed<boolean>(() => saving.value)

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
		// `originalDoc` is not touched by edits or by a save that failed.
		const fields = courseFieldsToSave(resource.doc, resource.originalDoc)
		let saved = false
		await submitResource(
			() =>
				setValue({
					doctype: 'LMS Course',
					name: courseName,
					fieldname: {
						...fields,
						related_courses: relatedCourses.value.map((c) => ({ course: c })),
					},
				}),
			{
				onSuccess({ message }) {
					saved = true
					docCall.mutate(message, { revalidate: false })
					updateMetaInfo('courses', resource.doc?.name, meta)
					toast.success(__('Course updated successfully'))
					savedMeta.value = JSON.stringify(meta)
					edited.value = false
					resource.reload()
					course.reload()
				},
				onError(error) {
					// shortcut: typed for frappe-ui errors but reads only `messages`; widen it once forms move over.
					reportAutosaveError(error as never)
				},
			}
		)
		return saved
	}

	function discardChanges(): void {
		edited.value = false
		showRequired.value = false
		resource.reload()
		if (resource.doc) loadMeta(resource.doc.name)
	}

	const form: CourseForm = {
		resource: resource as unknown as Resource<LMSCourse | null>,
		instructors,
		evaluator,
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
