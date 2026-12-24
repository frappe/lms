import { toast } from 'frappe-ui'
import { useFrappe } from '@/data'
import { computed, nextTick, ref } from 'vue'

interface BulkDeleteResult {
	deleted: number
	failed: string[]
	firstError?: string
}

interface BulkDeleteResponse {
	deleted: string[]
	failed: { name: string; error: string }[]
}

// Above Frappe's bulk_operation_async_threshold (default 20) the endpoint only
// queues a job, so a run goes in chunks of that size.
const CHUNK_SIZE = 20

// One request per chunk, in turn. The caller refetches once after the whole run.
export function useBulkDeleteDocs(doctype: string) {
	const { transport } = useFrappe()
	const url = `/api/v2/document/${encodeURIComponent(doctype)}/bulk_delete`
	const request = (names: string[]): Promise<BulkDeleteResponse | undefined> =>
		transport
			.request('POST', url, { body: { names } })
			.then((body) => body.data)

	return async (selections: Set<string>): Promise<BulkDeleteResult> => {
		const names = Array.from(selections)
		const failed: string[] = []
		let firstError: string | undefined
		for (let start = 0; start < names.length; start += CHUNK_SIZE) {
			const chunk = names.slice(start, start + CHUNK_SIZE)
			try {
				const response = await request(chunk)
				// A site with a lower threshold gets only a queued job's id back.
				if (!response?.deleted)
					throw new Error(
						__('The server queued this deletion. Refresh to see the result.'),
					)
				response.deleted.forEach((name) => selections.delete(name))
				for (const row of response.failed) {
					failed.push(row.name)
					// A refusal can carry no message.
					firstError ??= row.error || __('You may not delete this.')
				}
			} catch (error) {
				console.error(`Error deleting ${doctype}:`, error)
				failed.push(...chunk)
				firstError ??= (error as Error).message
			}
		}
		return { deleted: names.length - failed.length, failed, firstError }
	}
}

export interface BulkDeleteOutcome {
	deleted: number
	failed: number
	total: number
	error: string
}

export interface BulkDeleteActionOptions {
	// Called once per run, only when something actually went, so a page refetches
	// whatever it owns: the list, and any count resource fetched beside it.
	onDeleted?: () => void
	// A getter, not a string: `__()` resolves against translations that are not
	// necessarily loaded when a page's setup runs.
	announcement?: () => string
	success: (deleted: number) => string
	// Omit to report every failure through `partial`, whether or not anything
	// survived.
	allFailed?: (outcome: BulkDeleteOutcome) => string
	partial: (outcome: BulkDeleteOutcome) => string
}

// The delete banner action three list pages share: one run at a time, a refetch
// once the requests settle, and a toast separating a clean run from a partial
// one.
export function useBulkDeleteAction(
	doctype: string,
	options: BulkDeleteActionOptions,
) {
	// Not the native `disabled` attribute: that blurs the element it is set on,
	// and the banner is where the keyboard already is.
	const deleting = ref(false)
	const bulkDeleteDocs = useBulkDeleteDocs(doctype)

	// The trigger renders as its icon alone and frappe-ui reads `label` into
	// `aria-label`, so the in-flight state reaches everyone else through here. A
	// changed `aria-label` is not reliably re-read.
	const announcement = computed(() =>
		deleting.value && options.announcement ? options.announcement() : '',
	)

	async function run(
		selections: Set<string>,
		unselectAll?: () => void,
	): Promise<void> {
		// A run holds the banner up for its whole duration, so a second tap is
		// easy to make. It would resubmit names that have already gone, every one
		// 404s, and the run then reports failure for deletes that worked.
		if (deleting.value) return

		const total = selections.size
		if (!total) return

		deleting.value = true
		let result: BulkDeleteResult
		try {
			result = await bulkDeleteDocs(selections)
		} finally {
			deleting.value = false
		}

		const { deleted, failed, firstError } = result
		if (deleted) options.onDeleted?.()

		// Pruning the selection writes the list's own `role="status"`. Two polite
		// regions mutated in one flush is a dropped or doubled announcement, and the
		// toast lands on a tick of its own.
		if (options.announcement) await nextTick()

		if (!failed.length) {
			unselectAll?.()
			toast.success(options.success(deleted))
			return
		}

		const outcome: BulkDeleteOutcome = {
			deleted,
			failed: failed.length,
			total,
			error: firstError ?? '',
		}

		// Errors here ask the moderator to decide what to do next, and there is no
		// way to re-read a toast that has gone; the close button is already on.
		const stay = { duration: Infinity }
		if (!deleted && options.allFailed) {
			toast.error(options.allFailed(outcome), stay)
			return
		}

		toast.error(options.partial(outcome), stay)
	}

	return { deleting, announcement, run }
}
