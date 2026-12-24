import { computed, ref, toRaw, toValue, type MaybeRefOrGetter } from 'vue'
import { useFrappe } from '../context'
import { useSWR } from '../cache/useSWR'
import { hashKey, normalizeKey } from '../cache/keys'
import type { MaybeKey, SWRConfiguration } from '../types'
import { shouldPost, type Params } from './call'

export interface InfiniteOptions<Row> extends SWRConfiguration<Row[][]> {
	method: string
	/** `null` skips the read. */
	params: MaybeRefOrGetter<Params | null>
	pageLength: MaybeRefOrGetter<number>
	key?: MaybeKey
	post?: boolean
}

/**
 * A "load more" list from a method that pages by `start` and
 * `limit_page_length`. Every page sits in one cache entry, so invalidating the
 * method reloads from page one. Growing the limit instead would stop at the
 * server's page cap.
 */
export function useFrappeInfiniteCall<Row = any>(
	options: InfiniteOptions<Row>,
) {
	const { call } = useFrappe()
	const { method, params, pageLength } = options
	const limit = () => ({ limit_page_length: toValue(pageLength) })
	const key = () => {
		if (options.key !== undefined) return toValue(options.key)
		const p = toValue(params)
		return p ? [method, { ...p, ...limit() }, 'pages'] : null
	}
	const fetchPage = async (start: number) => {
		const p = { ...toValue(params), start, ...limit() }
		const send = (options.post ?? shouldPost(p, method)) ? call.post : call.get
		const body = await send.call(call, method, p)
		return (body as { message: Row[] }).message
	}
	const pages = useSWR<Row[][]>(key, async () => [await fetchPage(0)], options)

	const rows = computed(() => pages.data.value?.flat() ?? [])
	const hasMore = computed(
		() => (pages.data.value?.at(-1)?.length ?? 0) >= toValue(pageLength),
	)
	const isLoadingMore = ref(false)
	const currentHash = () => {
		const k = normalizeKey(key())
		return k && hashKey(k)
	}

	async function loadMore(): Promise<void> {
		if (isLoadingMore.value) return
		const loadingFor = currentHash()
		const base = toRaw(pages.data.value)
		isLoadingMore.value = true
		try {
			const next = await fetchPage(rows.value.length)
			// A page for old params, or after a refresh replaced the pages, would leave a gap.
			if (currentHash() !== loadingFor || pages.isFetching.value) return
			await pages.mutate(
				(old) =>
					toRaw(old) === base ? [...(old ?? []), next] : (old as Row[][]),
				{
					revalidate: false,
				},
			)
		} catch {
			// The rows loaded so far stay; Load more can be pressed again.
		} finally {
			isLoadingMore.value = false
		}
	}

	return {
		rows,
		loadMore,
		hasMore,
		isLoading: pages.isLoading,
		isFetching: computed(() => pages.isFetching.value || isLoadingMore.value),
		isLoadingMore,
		error: pages.error,
		refresh: pages.refresh,
	}
}
