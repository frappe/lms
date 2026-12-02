import { call } from 'frappe-ui'
import { computed, provide, reactive, ref, toRaw } from 'vue'
import type { ComputedRef, Ref } from 'vue'
import { updateMetaInfo } from '@/utils'
import { missingBatchFields } from '@/utils/batchForm'
import { sanitizeStringFields } from '@/utils/sanitizeOnWrite'
import { useDraftRecord } from '@/composables/useDraftRecord'
import {
	BATCH_FORM,
	type BatchForm,
	type BatchMeta,
} from '@/pages/Batches/composables/useBatchForm'
import type { BatchAssessment } from '@/pages/Batches/components/overview/assessmentTypes'
import type { LMSBatch } from '@/types/lms/LMSBatch'

export interface BatchDraft extends BatchForm {
	draft: NonNullable<BatchForm['draft']>
	hasEdits: ComputedRef<boolean>
	created: Ref<string | null>
}

function blankBatch(): Partial<LMSBatch> {
	return {
		title: '',
		description: '',
		batch_details: '',
		category: undefined,
		start_date: undefined,
		end_date: undefined,
		start_time: '',
		end_time: '',
		timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
		medium: 'Online',
		seat_count: 0,
		published: 0,
		paid_batch: 0,
		allow_self_enrollment: 0,
		certification: 0,
		evaluation: 0,
	}
}

/** The insert payload: the batch with its instructors, courses and assessments. */
export function batchInsertDoc(
	doc: Partial<LMSBatch>,
	instructors: string[],
	courses: string[],
	assessments: BatchAssessment[]
): Record<string, unknown> {
	const fields = { ...toRaw(doc) } as Record<string, unknown>
	sanitizeStringFields(fields)
	return {
		...fields,
		doctype: 'LMS Batch',
		instructors: instructors.map((instructor) => ({ instructor })),
		courses: courses.map((course) => ({ course })),
		assessment: assessments.map((row) => ({
			assessment_type: row.assessment_type,
			assessment_name: row.assessment_name,
		})),
	}
}

/**
 * A batch that exists only on the page until its first save. It offers the
 * same form the batch overview edits, so the overview renders it unchanged.
 */
export function useBatchDraft(onCreated?: (name: string) => void): BatchDraft {
	const doc = reactive(blankBatch()) as LMSBatch
	const instructors = ref<string[]>([])
	const meta = reactive<BatchMeta>({ description: '', keywords: '' })
	const courses = ref<string[]>([])
	const assessments = ref<BatchAssessment[]>([])

	async function create(): Promise<string> {
		const batch = await call('frappe.client.insert', {
			doc: batchInsertDoc(
				doc,
				instructors.value,
				courses.value,
				assessments.value
			),
		})
		if (meta.description || meta.keywords) {
			updateMetaInfo('batches', batch.name, meta)
		}
		return batch.name
	}

	const draft = useDraftRecord({
		missingFields: computed(() =>
			missingBatchFields({ doc, instructors: instructors.value })
		),
		snapshot: () => [
			doc,
			instructors.value,
			meta,
			courses.value,
			assessments.value,
		],
		create,
		failureMessage: __('Could not create the batch'),
		onCreated,
	})

	const form: BatchDraft = {
		...draft,
		doc: computed(() => doc),
		instructors,
		meta,
		draft: { courses, assessments },
	}
	provide(BATCH_FORM, form)
	return form
}
