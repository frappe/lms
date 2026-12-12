import { createDocumentResource, toast } from 'frappe-ui'
import type { FrappeResourceError } from 'frappe-ui'
import {
	computed,
	inject,
	provide,
	reactive,
	ref,
	shallowRef,
	toRaw,
	watch,
} from 'vue'
import type { ComputedRef, InjectionKey, Ref } from 'vue'
import { missingBatchFields } from '@/utils/batchForm'
import { useRequiredRings, type RecordForm } from '@/composables/useRecordForm'
import { getMetaInfo, updateMetaInfo } from '@/utils'
import { reportAutosaveError, submitResource } from '@/utils/resource'
import { changedFields } from '@/utils/formSave'
import { editorsOf } from '@/utils/people'
import type { LMSBatch } from '@/types/lms/LMSBatch'
import type { BatchAssessment } from '@/pages/Batches/components/overview/assessmentTypes'
import type { BatchDetails, Resource } from '@/types'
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
	const resource = shallowRef(createBatchResource(batchName()))
	const doc = computed<LMSBatch | null>(() => resource.value.doc ?? null)
	const instructors = editorsOf(() => doc.value)
	const meta = reactive<BatchMeta>({ description: '', keywords: '' })
	const savedState = ref<string | null>(null)
	const savedMeta = ref<string>('')

	function createBatchResource(name: string): Resource<LMSBatch | null> {
		return createDocumentResource({
			doctype: 'LMS Batch',
			name,
			auto: false,
		}) as Resource<LMSBatch | null>
	}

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

	watch(batchName, (name) => {
		savedState.value = null
		resource.value = createBatchResource(name)
		if (enabled()) resource.value.reload()
	})

	// A copy the browser kept from an earlier visit is not what the server holds now: the form
	// loads until the server has answered, so a save has that to compare with.
	const fromServer = () =>
		Boolean((resource.value as { originalDoc?: object | null }).originalDoc)
	watch(enabled, (on) => on && !fromServer() && resource.value.reload(), {
		immediate: true,
	})

	// A save swaps in the server's doc too, so this also re-baselines after one.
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

	const isSaving = computed<boolean>(() =>
		Boolean(resource.value.setValue.loading)
	)

	async function submit(): Promise<boolean> {
		if (isSaving.value || stillLoading() || !checkRequired()) return false
		return isDirty.value ? updateBatch() : true
	}

	// Until the server has answered, the form shows the browser's copy and a save would send all
	// of it. The load replaces that copy when it lands, so the save waits for it.
	function stillLoading(): boolean {
		if (fromServer()) return false
		toast.warning(__('Still loading this batch. Save again in a moment.'))
		return true
	}

	// Only what was changed in the form: its copy is older than a publish from the header.
	function payload(): Record<string, unknown> {
		const original = (resource.value as { originalDoc?: LMSBatch | null })
			.originalDoc
		return changedFields(
			toRaw(doc.value),
			asTheFormHoldsIt(original),
			UNSAVED_KEYS
		)
	}

	async function updateBatch(): Promise<boolean> {
		if (!doc.value) return false
		const metaChanged = isMetaDirty.value
		let isSaved = false
		await submitResource<LMSBatch>(resource.value.setValue, payload(), {
			onSuccess(saved) {
				isSaved = true
				if (metaChanged) {
					updateMetaInfo('batches', saved.name, meta)
					savedMeta.value = JSON.stringify(meta)
				}
				toast.success(__('Batch saved'))
				batch.reload()
			},
			onError(error: FrappeResourceError) {
				reportAutosaveError(error)
			},
		})
		return isSaved
	}

	// Adding a course adds its Graders. A form that missed them would save People without them.
	function addPeople(rows: LMSBatch['people'] = []): void {
		const original = (resource.value as { originalDoc?: LMSBatch | null })
			.originalDoc
		if (!doc.value || !original) return
		const wasDirty = isDirty.value
		const without = (held: LMSBatch['people'] = []) =>
			rows.filter(
				(row) =>
					!held.some((h) => h.member === row.member && h.role === row.role)
			)
		// Compared with what the server had, so an unsaved removal is not undone.
		const added = without(original.people)
		original.people = [...(original.people ?? []), ...added]
		doc.value.people = [
			...(doc.value.people ?? []),
			...added.filter((row) => without(doc.value?.people).includes(row)),
		]
		if (!wasDirty) savedState.value = currentState.value
	}

	function discardChanges(): void {
		if (savedMeta.value) Object.assign(meta, JSON.parse(savedMeta.value))
		showRequired.value = false
		resource.value.reload()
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
