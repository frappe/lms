import { computed, ref, watch } from 'vue'
import type { Ref } from 'vue'
import { useFrappe, useFrappeGetCall } from '@/data'
import type { SWRConfiguration } from '@/data'

type Params = Record<string, unknown>

/**
 * A "load more" list from a method that pages by `start` and
 * `limit_page_length`. The first page is a cached read; later pages are
 * appended. Growing the limit instead would stop at the server's page cap.
 * A `null` from `params` skips the read. Pass `POST` when a param is a dict:
 * a GET sends it as a JSON string, which a `dict`-typed endpoint refuses.
 */
export function usePagedCall<Row>(
	method: string,
	params: () => Params | null,
	pageLength: Ref<number>,
	options?: SWRConfiguration<{ message: Row[] }>,
	type: 'GET' | 'POST' = 'GET'
) {
	const { call } = useFrappe()
	const pageParams = (start: number): Params => ({
		...params(),
		start,
		limit_page_length: pageLength.value,
	})
	const first = useFrappeGetCall<{ message: Row[] }>(
		() => (params() ? method : null),
		() => pageParams(0),
		undefined,
		options,
		type
	)
	const more = ref([]) as Ref<Row[]>
	const lastPageSize = ref<number | null>(null)
	const loadingMore = ref(false)
	let generation = 0

	const firstRows = computed(() => first.data.value?.message ?? [])
	const rows = computed(() => [...firstRows.value, ...more.value])
	const hasNextPage = computed(
		() => (lastPageSize.value ?? firstRows.value.length) >= pageLength.value
	)
	const loading = computed(() => first.isValidating.value || loadingMore.value)

	const reset = () => {
		generation++
		more.value = []
		lastPageSize.value = null
		loadingMore.value = false
	}
	watch(() => JSON.stringify(pageParams(0)), reset)

	async function next(): Promise<void> {
		if (loadingMore.value) return
		const id = generation
		loadingMore.value = true
		try {
			const verb = type === 'GET' ? 'get' : 'post'
			const { message } = await call[verb]<{ message: Row[] }>(
				method,
				pageParams(rows.value.length)
			)
			if (id !== generation) return
			more.value = [...more.value, ...message]
			lastPageSize.value = message.length
		} catch {
			// The rows loaded so far stay; Load more can be pressed again.
		} finally {
			if (id === generation) loadingMore.value = false
		}
	}

	function reload() {
		reset()
		return first.mutate()
	}

	return { rows, hasNextPage, loading, next, reload, error: first.error }
}
