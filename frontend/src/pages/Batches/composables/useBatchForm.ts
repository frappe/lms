import { toast } from 'frappe-ui'
import { computed, inject, provide, reactive, ref, toRaw, watch } from 'vue'
import type { ComputedRef, InjectionKey, Ref } from 'vue'
import { missingBatchFields } from '@/utils/batchForm'
import { useRequiredRings, type RecordForm } from '@/composables/useRecordForm'
import { getMetaInfo, updateMetaInfo } from '@/utils'
import { reportAutosaveError, submitResource } from '@/utils/resource'
import { useFrappeGetDoc, useFrappeUpdateDoc } from '@/data'
import type { FrappeError } from '@/data'
import type { FrappeResourceError } from 'frappe-ui'
import { changedFields } from '@/utils/formSave'
import { editorsOf } from '@/utils/people'
import type { LMSBatch } from '@/types/lms/LMSBatch'
import type { BatchAssessment } from '@/pages/Batches/components/overview/assessmentTypes'
import type { BatchDetails } from '@/types'
import type { BatchDetailsResource } from '@/composables/useBatchForms'

const CHECKBOXES = [
	'published',
	'paid_batch',
	'allow_self_enrollment',
	'allow_late_enrollment',
	'certification',
	'evaluation',
	'enable_country_prices',
] as const

// Child tables other forms own: this form never saves them. Instructors derive
// from People, and only Moderators may write them.
const UNSAVED_KEYS = [
	'modified',
	'courses',
	'assessment',
	'timetable',
	'timetable_legends',
	'instructors',
]

export interface BatchMeta {
	description: string
	keywords: string
}

export interface BatchForm extends RecordForm {
	doc: ComputedRef<LMSBatch | null>
	instructors: Ref<string[]>
	meta: BatchMeta
	/** Takes in People rows the server added, keeping unsaved edits. */
	addPeople?: (rows: LMSBatch['people']) => void
	/** Set only before a new batch's first save: what to create with it. */
	draft?: {
		courses: Ref<string[]>
		assessments: Ref<BatchAssessment[]>
	}
}

export const BATCH_FORM: InjectionKey<BatchForm> = Symbol('batchForm')

/** The editing form, or null where the page is read-only. */
export function injectBatchForm(): BatchForm | null {
	return inject(BATCH_FORM, null)
}

const pad = (time: string): string => {
	const [hours, minutes] = (time || '').split(':')
	if (!minutes) return time
	return `${hours.padStart(2, '0')}:${minutes}`
}

function normalize(doc: LMSBatch): void {
	doc.start_time = pad(doc.start_time)
	doc.end_time = pad(doc.end_time)
	for (const key of CHECKBOXES) {
		;(doc as Record<string, unknown>)[key] = Boolean(doc[key])
	}
}

/**
 * The server's copy with its times written as the form writes them, so a time the form only
 * padded (9:30:00 to 09:30) does not count as changed and get saved over a newer one.
 */
export function asTheFormHoldsIt(
	original: LMSBatch | null | undefined
): LMSBatch | null {
	if (!original) return null
	return {
		...original,
		start_time: pad(original.start_time),
		end_time: pad(original.end_time),
	}
}

/**
 * The batch's editable state, shared by the Overview and Settings tabs.
 * Loads only while `enabled` is true, so learners never fetch the raw doc.
 */
export function useBatchForm(
	batchName: () => string,
	batch: BatchDetailsResource<BatchDetails>,
	enabled: () => boolean
): BatchForm {
	// The form edits its own copy, so the cached server copy stays as sent.
	const local = ref<LMSBatch | null>(null)
	const original = ref<LMSBatch | null>(null)
	const doc = computed<LMSBatch | null>(() => local.value)
	const instructors = editorsOf(() => doc.value)
	const meta = reactive<BatchMeta>({ description: '', keywords: '' })
	const savedState = ref<string | null>(null)
	const savedMeta = ref<string>('')

	// Once enabled it stays loaded, as student view only hides the form.
	const wanted = ref<boolean>(false)
	watch(enabled, (on) => on && (wanted.value = true), { immediate: true })
	const server = useFrappeGetDoc<LMSBatch>('LMS Batch', () =>
		wanted.value ? batchName() : null
	)
	const { updateDoc, loading: saving } = useFrappeUpdateDoc<LMSBatch>()

	// A save swaps in the server's doc too, so this also re-baselines after one.
	watch(
		server.data,
		(loaded) => {
			if (!loaded || loaded.name !== batchName()) return
			original.value = structuredClone(toRaw(loaded)) as LMSBatch
			local.value = structuredClone(toRaw(loaded)) as LMSBatch
		},
		{ immediate: true }
	)

	const currentState = computed<string>(() => JSON.stringify(doc.value))
	const isMetaDirty = computed(() => JSON.stringify(meta) !== savedMeta.value)
	const isDirty = computed<boolean>(
		() =>
			savedState.value !== null &&
			(currentState.value !== savedState.value || isMetaDirty.value)
	)

	const missingFields = computed(() =>
		missingBatchFields({ doc: doc.value, instructors: instructors.value })
	)
	const { showRequired, isMissing, previewRequired, checkRequired } =
		useRequiredRings(missingFields)

	watch(batchName, () => {
		savedState.value = null
		local.value = null
		original.value = null
	})

	const fromServer = () => Boolean(original.value)

	watch(
		doc,
		(loaded, previous) => {
			if (!loaded) return
			applyServerData(loaded)
			if (loaded.name !== previous?.name) loadMeta(loaded.name)
		},
		{ immediate: true }
	)

	function applyServerData(loaded: LMSBatch): void {
		normalize(loaded)
		savedState.value = currentState.value
	}

	function loadMeta(name: string): void {
		getMetaInfo('batches', name, meta).then(() => {
			savedMeta.value = JSON.stringify(meta)
		})
	}

	const isSaving = computed<boolean>(() => saving.value)

	async function submit(): Promise<boolean> {
		if (isSaving.value || stillLoading() || !checkRequired()) return false
		return isDirty.value ? updateBatch() : true
	}

	// Until the server has answered there is nothing to compare a save with.
	function stillLoading(): boolean {
		if (fromServer()) return false
		toast.warning(__('Still loading this batch. Save again in a moment.'))
		return true
	}

	// Only what was changed in the form: its copy is older than a publish from the header.
	function payload(): Record<string, unknown> {
		return changedFields(
			toRaw(doc.value),
			asTheFormHoldsIt(original.value),
			UNSAVED_KEYS
		)
	}

	async function updateBatch(): Promise<boolean> {
		if (!doc.value) return false
		const metaChanged = isMetaDirty.value
		let isSaved = false
		const name = doc.value.name
		await submitResource(() => updateDoc('LMS Batch', name, payload()), {
			onSuccess(saved) {
				server.mutate(saved, { revalidate: false })
				isSaved = true
				if (metaChanged) {
					updateMetaInfo('batches', saved.name, meta)
					savedMeta.value = JSON.stringify(meta)
				}
				toast.success(__('Batch saved'))
				batch.reload()
			},
			onError(error: FrappeError) {
				// shortcut: reportAutosaveError is still typed for frappe-ui errors; drop the cast once it takes FrappeError.
				reportAutosaveError(error as unknown as FrappeResourceError)
			},
		})
		return isSaved
	}

	// Adding a course adds its Graders. A form that missed them would save People without them.
	function addPeople(rows: LMSBatch['people'] = []): void {
		const saved = original.value
		if (!doc.value || !saved) return
		const wasDirty = isDirty.value
		const without = (held: LMSBatch['people'] = []) =>
			rows.filter(
				(row) =>
					!held.some((h) => h.member === row.member && h.role === row.role)
			)
		// Compared with what the server had, so an unsaved removal is not undone.
		const added = without(saved.people)
		saved.people = [...(saved.people ?? []), ...added]
		doc.value.people = [
			...(doc.value.people ?? []),
			...added.filter((row) => without(doc.value?.people).includes(row)),
		]
		if (!wasDirty) savedState.value = currentState.value
	}

	function discardChanges(): void {
		if (savedMeta.value) Object.assign(meta, JSON.parse(savedMeta.value))
		showRequired.value = false
		if (original.value) local.value = structuredClone(toRaw(original.value))
		server.mutate()
	}

	const form: BatchForm = {
		doc,
		instructors,
		meta,
		addPeople,
		isDirty,
		showRequired,
		missingFields,
		isMissing,
		previewRequired,
		submit,
		isSaving,
		discardChanges,
	}
	provide(BATCH_FORM, form)
	return form
}
