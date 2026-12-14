import { dialog, toast } from 'frappe-ui'
import { inject, provide } from 'vue'
import type { InjectionKey } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { openBatchForm } from '@/composables/useBatchForms'
import { useFrappe, useFrappePostCall, useFrappeMutation } from '@/data'

import type { BatchDetails } from '@/types'
import type { BatchDetailsResource } from '@/composables/useBatchForms'

export interface BatchManage {
	publishing: () => boolean
	togglePublish: () => void
	deleteBatch: () => void
	generateCertificates: () => void
}

export const BATCH_MANAGE: InjectionKey<BatchManage> = Symbol('batchManage')

export function injectBatchManage(): BatchManage | null {
	return inject(BATCH_MANAGE, null)
}

/** Publish, delete and certificate actions for the header menu and Settings. */
export function useBatchManage(
	batch: BatchDetailsResource<BatchDetails>
): BatchManage {
	const router = useRouter()
	const route = useRoute()

	const { call } = useFrappe()
	const { call: setValue, loading: publishing } = useFrappePostCall(
		'frappe.client.set_value'
	)

	const setValueMutation = useFrappeMutation({ run: setValue })

	function togglePublish(): Promise<void> {
		return setValueMutation.run(
			{
				doctype: 'LMS Batch',
				name: batch.data?.name,
				fieldname: 'published',
				value: batch.data?.published ? 0 : 1,
			},
			{
				onSuccess() {
					toast.success(
						batch.data?.published
							? __('Batch unpublished')
							: __('Batch published')
					)
					batch.reload()
				},
				onError(error) {
					toast.error(
						error.messages?.[0] || __('Could not update publish status')
					)
				},
			}
		)
	}

	function trashBatch(close: () => void): Promise<void> {
		return call
			.post('lms.lms.doctype.lms_batch.lms_batch.delete_batch', {
				batch: batch.data?.name,
			})
			.then(() => {
				toast.success(__('Batch deleted successfully'))
				close()
				router.push({ name: 'Batches' })
			})
	}

	function deleteBatch(): void {
		dialog.confirm({
			title: __('Delete this batch?'),
			message: __(
				'Deleting this batch will also delete all its data including enrolled students, linked courses, assessments, feedback and discussions. Are you sure you want to continue?'
			),
			actions: [
				{
					label: __('Delete'),
					theme: 'red',
					variant: 'solid',
					onClick: ({ close }) => trashBatch(close),
				},
			],
		})
	}

	const manage: BatchManage = {
		publishing: () => publishing.value,
		togglePublish: () => {
			if (!publishing.value) void togglePublish()
		},
		deleteBatch,
		generateCertificates: () =>
			openBatchForm(
				router,
				'BulkCertificates',
				batch.data?.name ?? '',
				route.hash
			),
	}
	provide(BATCH_MANAGE, manage)
	return manage
}
