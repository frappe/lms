import { toast } from 'frappe-ui'
import { inject, ref, watch } from 'vue'
import type { ComputedRef, InjectionKey, Ref } from 'vue'
import type { CourseFormContext } from '@/types'
import { joinLabels, type MissingField } from '@/utils/courseForm'

/** What FormSaveButton and the page guards need from a course or batch form. */
export interface RecordForm {
	isDirty: Readonly<Ref<boolean>>
	missingFields: ComputedRef<MissingField[]>
	showRequired: Ref<boolean>
	isMissing: (key: string) => boolean
	previewRequired: (on: boolean) => void
	isSaving: ComputedRef<boolean>
	/** Resolves true once the record is saved or had nothing to save. */
	submit: () => Promise<boolean>
	/** Drops unsaved edits and reloads the stored record. */
	discardChanges?: () => void
	/** Set only before the first save: anything typed since the page opened. */
	hasEdits?: ComputedRef<boolean>
}

export const COURSE_FORM: InjectionKey<CourseFormContext> = Symbol('courseForm')

/** The course editing form, or null where the page is read-only. */
export function injectCourseForm(): CourseFormContext | null {
	return inject(COURSE_FORM, null)
}

/**
 * Rings the empty required fields while Save is hovered, and after a save
 * with gaps until they are filled.
 */
export function useRequiredRings(missingFields: ComputedRef<MissingField[]>) {
	const showRequired = ref<boolean>(false)
	let pinned = false

	const isMissing = (key: string): boolean =>
		showRequired.value && missingFields.value.some((f) => f.key === key)

	watch(missingFields, (missing) => {
		if (missing.length) return
		showRequired.value = false
		pinned = false
	})

	function previewRequired(on: boolean): void {
		if (on) showRequired.value = missingFields.value.length > 0
		else if (!pinned) showRequired.value = false
	}

	/** True when the form can save; otherwise rings the gaps and names them. */
	function checkRequired(): boolean {
		if (!missingFields.value.length) return true
		showRequired.value = true
		pinned = true
		toast.error(
			__('Add {0} before saving.').format(
				joinLabels(missingFields.value.map((f) => f.label))
			)
		)
		return false
	}

	return { showRequired, isMissing, previewRequired, checkRequired }
}

/** The form as the unsaved-changes guard and confirmUnsavedChanges read it. */
export function unsavedChangesOf(form: RecordForm) {
	return {
		isDirty: () => form.isDirty.value,
		isSaving: () => form.isSaving.value,
		save: form.submit,
		discard: () => form.discardChanges?.(),
	}
}
