import {
	computed,
	getCurrentScope,
	nextTick,
	onScopeDispose,
	reactive,
	ref,
	shallowRef,
	watch,
	type Ref,
} from 'vue'
import { until } from '@vueuse/core'
import {
	useFrappe,
	useFrappeGetDocList,
	type Filter,
	type FrappeError,
} from '@/data'
import type { SettingsListRow } from '@/types/settingsList'

export const SETTINGS_PAGE_LENGTH = 13

/**
 * The settings lists on screen, by doctype. A row action lives in a config
 * module handed the row and nothing else, so a delete has no way to tell
 * the list to refetch.
 */
const liveLists = new Map<string, Set<{ reload: () => Promise<unknown> }>>()

/** Refetches every list showing `doctype`, first page first. */
export function reloadSettingsLists(doctype: string): Promise<unknown> {
	const lists = liveLists.get(doctype)
	if (!lists?.size) return Promise.resolve()
	return Promise.all([...lists].map((list) => list.reload()))
}

export type SettingsListFilters = Record<string, any> | any[][]

export interface SettingsListResourceOptions {
	doctype: string
	fields: string[]
	searchFields?: string[]
	/** SQL order, e.g. `issued_on desc, creation desc`. */
	orderBy?: string
	filters?: SettingsListFilters
	/** Keeps the rows across page loads, as frappe-ui's `cache` did. */
	cache?: string | string[]
	auto?: boolean
	transform?: (data: any[]) => any[]
}

/**
 * What a rendered list needs, and nothing about where the rows came from.
 * A doctype list and a method-backed one differ in how they fetch, but a
 * panel renders them identically, which is what lets SettingsListPanel hold either.
 */
export interface SettingsListView<TRow = Record<string, any>> {
	search: string
	rows: TRow[]
	loading: boolean
	/** The failure of the last fetch, unset once one succeeds. */
	error?: unknown
	hasNextPage: boolean
	loadMore: () => Promise<unknown>
	reload: () => Promise<unknown>
}

export interface SettingsListSource<TRow = Record<string, any>>
	extends SettingsListView<TRow> {
	applyFilters: (filters: SettingsListFilters) => Promise<unknown>
	remove: (
		name: string,
		callbacks?: {
			onSuccess?: () => void
			onError?: (error: FrappeError) => void
		}
	) => Promise<unknown>
}

export type SettingsListResource<TRow = Record<string, any>> =
	SettingsListSource<TRow>

// `a desc, b desc` as the SDK's `{ field, order }`, which it joins back with a space.
const parseOrderBy = (orderBy?: string) => {
	const match = orderBy?.match(/^(.*?)\s+(asc|desc)$/i)
	if (!orderBy || !match) return orderBy ? { field: orderBy } : undefined
	return { field: match[1], order: match[2].toLowerCase() as 'asc' | 'desc' }
}

const searchFilters = (
	fields: string[] | undefined,
	term: string
): Filter[] | undefined =>
	term && fields?.length
		? fields.map((field): Filter => [field, 'like', `%${term}%`])
		: undefined

const register = (key: string, source: { reload: () => Promise<unknown> }) => {
	const registered = liveLists.get(key) ?? new Set()
	registered.add(source)
	liveLists.set(key, registered)
	// A panel that has gone leaves nothing to refetch. Guarded because this is
	// also called outside a component, where there is no scope to dispose.
	if (getCurrentScope()) onScopeDispose(() => registered.delete(source))
}

/**
 * A doctype's rows, searched and filtered on the server. Load More widens the
 * limit by a page, so a search or filter goes back to the first page.
 */
export function useSettingsListResource<TRow = Record<string, any>>(
	options: SettingsListResourceOptions
): SettingsListSource<TRow> {
	const search = ref('')
	const filters = shallowRef(options.filters ?? {})
	const pages = ref(1)
	const wanted = ref(options.auto ?? true)
	// Before the list's own watcher, so a search fetches one first page.
	watch(search, () => (pages.value = 1))

	const list = useFrappeGetDocList<TRow, SettingsListRow>(
		() => (wanted.value ? options.doctype : null),
		() => ({
			fields: options.fields,
			// A dict reads as get_list's own filters too.
			filters: filters.value as Filter[],
			orFilters: searchFilters(options.searchFields, search.value),
			orderBy: parseOrderBy(options.orderBy),
			limit: SETTINGS_PAGE_LENGTH * pages.value,
		}),
		undefined,
		{ persist: Boolean(options.cache) }
	)

	const rows = computed(() => {
		const data = list.data.value ?? []
		return options.transform ? options.transform(data) : data
	})

	const settle = () => until(list.isValidating).toBe(false)

	// Back to the first page, refetched even when it is cached.
	const reload = async () => {
		wanted.value = true
		pages.value = 1
		await nextTick()
		await list.mutate()
	}

	const applyFilters = async (next: SettingsListFilters) => {
		filters.value = next
		pages.value = 1
		await nextTick()
		await settle()
	}

	const loadMore = async () => {
		pages.value += 1
		await nextTick()
		await settle()
	}

	const remove: SettingsListSource<TRow>['remove'] = async (
		name,
		callbacks = {}
	) => {
		try {
			await useFrappe().call.post('frappe.client.delete', {
				doctype: options.doctype,
				name,
			})
		} catch (error) {
			callbacks.onError?.(error as FrappeError)
			return
		}
		await reload()
		callbacks.onSuccess?.()
	}

	const source = reactive({
		search,
		rows,
		loading: list.isValidating,
		error: list.error,
		hasNextPage: computed(
			() => (list.data.value?.length ?? 0) >= SETTINGS_PAGE_LENGTH * pages.value
		),
		loadMore,
		reload,
		applyFilters,
		remove,
	}) as SettingsListSource<TRow>

	register(options.doctype, source)
	return source
}

export interface SettingsMethodResourceOptions {
	/** A whitelisted method returning one page of rows. */
	method: string
	/**
	 * The doctype the rows belong to, as an invalidation key only:
	 * `reloadSettingsLists(doctype)` reaches this list too, so a delete from a
	 * row menu can refetch without holding the resource behind it.
	 */
	doctype?: string
	/** Extra request params, read at call time: a header filter's value. */
	params?: () => Record<string, unknown>
	/**
	 * The server's own page size. Load More is offered while a page comes back
	 * full, so this has to match what the method pages at.
	 */
	pageLength?: number
	auto?: boolean
}

/**
 * A settings list backed by a whitelisted method rather than a doctype,
 * paged by `start` offsets the method answers.
 */
export function useSettingsMethodResource<TRow = Record<string, any>>(
	options: SettingsMethodResourceOptions
): SettingsListView<TRow> {
	const search = ref('')
	const rows = ref([]) as Ref<TRow[]>
	const start = ref(0)
	// The offset of the request in flight, which is the rows' own offset only
	// once that request succeeds.
	const requestStart = ref(0)
	const hasNextPage = ref(false)
	const loading = ref(false)
	const error = ref<unknown>(null)
	const pageLength = options.pageLength ?? SETTINGS_PAGE_LENGTH

	// Settings list methods are reads, which the server serves on GET only.
	const fetchRows = async (): Promise<TRow[] | null> => {
		const { message } = await useFrappe().call.get(options.method, {
			search: search.value,
			start: requestStart.value,
			...options.params?.(),
		})
		return message
	}

	// A request carries no sequence and aborts nothing, so two calls in
	// flight both resolve and both append. Each call takes a token,
	// and a superseded response is dropped, so the newer one owns the offset.
	let requestToken = 0

	// The search and filter the rows on screen answer.
	const queryOf = () => JSON.stringify([search.value, options.params?.()])
	let rowsQuery = queryOf()

	// A failed page changes nothing, so the rows on screen stay for the user to
	// retry. A first page for a new search or filter clears the old rows, which
	// would otherwise read as its matches; and the old offset cannot continue
	// it, so Load More stays off until that page lands.
	const fetchPage = async (offset = start.value): Promise<void> => {
		const token = ++requestToken
		loading.value = true
		requestStart.value = offset
		const query = queryOf()
		if (offset === 0) {
			hasNextPage.value = false
			if (query !== rowsQuery) rows.value = []
		}
		let data: TRow[] | null = null
		let failure: unknown = null
		try {
			data = await fetchRows()
		} catch (caught) {
			failure = caught
			console.error(caught)
		}
		if (token !== requestToken) return
		loading.value = false
		error.value = failure
		if (!data) return
		rows.value = offset === 0 ? data : rows.value.concat(data)
		rowsQuery = query
		// Paged by what the server actually returned, not the constant. An
		// exact-equality check would hide Load More the moment the two disagree.
		start.value = offset + data.length
		hasNextPage.value = data.length >= pageLength
	}

	// Back to the first page: the search term and filter both go to the server,
	// so a match past page one is reachable without Load More. The first page
	// replaces the rows when it lands.
	const reload = (): Promise<void> => fetchPage(0)

	watch(search, () => reload())

	if (options.auto ?? true) reload()

	const source = reactive({
		search,
		rows,
		loading,
		error,
		hasNextPage,
		// A second click while a page loads would ask for the same offset again.
		loadMore: () => (loading.value ? Promise.resolve() : fetchPage()),
		reload,
	}) as SettingsListView<TRow>

	register(options.doctype ?? options.method, source)
	return source
}
