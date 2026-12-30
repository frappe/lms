import { toast } from 'frappe-ui'
import type { FrappeResourceError } from 'frappe-ui'
import { computed, ref } from 'vue'
import type { ComputedRef } from 'vue'
import { useRequiredRings } from '@/composables/useRecordForm'
import { cleanError } from '@/utils'
import type { MissingField } from '@/utils/courseForm'

/**
 * A course or batch that exists only on the page until its first save:
 * the required rings, edits since the page opened, and one create at a time.
 */
export function useDraftRecord(options: {
	missingFields: ComputedRef<MissingField[]>
	/** Everything the page edits, compared with what it opened with. */
	snapshot: () => unknown
	/** Inserts the record and resolves its name. */
	create: () => Promise<string>
	failureMessage: string
	onCreated?: (name: string) => void
}) {
	const { showRequired, isMissing, previewRequired, checkRequired } =
		useRequiredRings(options.missingFields)
	const saving = ref<boolean>(false)
	const created = ref<string | null>(null)
	const pristine = JSON.stringify(options.snapshot())

	async function submit(): Promise<boolean> {
		if (saving.value || !checkRequired()) return false
		saving.value = true
		try {
			created.value = await options.create()
			options.onCreated?.(created.value)
			return true
		} catch (error) {
			toast.error(
				cleanError((error as FrappeResourceError).messages?.[0]) ||
					options.failureMessage
			)
			return false
		} finally {
			saving.value = false
		}
	}

	return {
		saving,
		missingFields: options.missingFields,
		showRequired,
		isMissing,
		previewRequired,
		isDirty: computed(() => true),
		isSaving: computed(() => saving.value),
		submit,
		created,
		hasEdits: computed<boolean>(
			() => !created.value && JSON.stringify(options.snapshot()) !== pristine
		),
	}
}
