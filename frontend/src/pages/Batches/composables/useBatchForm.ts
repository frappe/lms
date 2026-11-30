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
import { membersWith, withMembers } from '@/utils/people'
import type { LMSBatch } from '@/types/lms/LMSBatch'
import type { BatchAssessment } from '@/pages/Batches/components/overview/assessmentTypes'
import type { BatchDetails, Resource } from '@/types'

const CHECKBOXES = [
	'published',
	'paid_batch',
	'allow_self_enrollment',
	'allow_late_enrollment',
	'certification',
	'evaluation',
	'enable_country_prices',
] as const

// Child tables other forms own: a whole-doc save must not overwrite them.
const UNSAVED_KEYS = [
	'modified',
	'courses',
	'assessment',
	'timetable',
	'timetable_legends',
]

export interface BatchMeta {
	description: string
	keywords: string
}

export interface BatchForm extends RecordForm {
	doc: ComputedRef<LMSBatch | null>
	instructors: Ref<string[]>
	meta: BatchMeta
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
 * The batch's editable state, shared by the Overview and Settings tabs.
 * Loads only while `enabled` is true, so learners never fetch the raw doc.
 */
export function useBatchForm(
	batchName: () => string,
	batch: Resource<BatchDetails | null>,
	enabled: () => boolean
): BatchForm {
	const resource = shallowRef(createBatchResource(batchName()))
	const doc = computed<LMSBatch | null>(() => resource.value.doc ?? null)
	// The instructors learners see are the Editors in People, which owns them.
	const instructors = computed<string[]>({
		get: () => membersWith(doc.value?.people, 'Editor'),
		set: (editors) => {
			if (doc.value)
				doc.value.people = withMembers(doc.value.people, 'Editor', editors)
		},
	})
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

	watch(enabled, (on) => on && !doc.value && resource.value.reload(), {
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
		if (isSaving.value || !checkRequired()) return false
		return isDirty.value ? updateBatch() : true
	}

	function payload(): Record<string, unknown> {
		const fields: Record<string, unknown> = { ...toRaw(doc.value) }
		for (const key of UNSAVED_KEYS) delete fields[key]
		return fields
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

	function discardChanges(): void {
		if (savedMeta.value) Object.assign(meta, JSON.parse(savedMeta.value))
		showRequired.value = false
		resource.value.reload()
	}

	const form: BatchForm = {
		doc,
		instructors,
		meta,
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
