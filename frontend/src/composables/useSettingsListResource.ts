import {
	computed,
	getCurrentScope,
	onScopeDispose,
	reactive,
	ref,
	watch,
	type Ref,
} from 'vue'
import { createListResource, createResource } from 'frappe-ui'
import type { FrappeResourceError } from 'frappe-ui'

export const SETTINGS_PAGE_LENGTH = 13

/**
 * The settings lists on screen, by doctype. A row action lives in a config
 * module handed the row and nothing else, so a delete has no way to tell
 * the list to refetch. frappe-ui keeps this registry internally only.
 */
const liveLists = new Map<string, Set<{ reload: () => Promise<unknown> }>>()

/** Refetches every list showing `doctype`, first page first. */
export function reloadSettingsLists(doctype: string): Promise<unknown> {
	const lists = liveLists.get(doctype)
	if (!lists?.size) return Promise.resolve()
	return Promise.all([...lists].map((list) => list.reload()))
}

export interface ResourceCallbacks<T = unknown> {
	onSuccess?: (data: T) => void
	onError?: (error: FrappeResourceError) => void
}

/**
 * The slice of frappe-ui's list resource the settings panels touch. Declared
 * here because the package ships `ListResource` only as an internal .d.ts and
 * re-exports neither it nor the path, so there is nothing to import.
 */
export interface SettingsListResource<TRow = Record<string, any>> {
	data: TRow[] | null
	start: number
	pageLength: number
	hasNextPage: boolean
	list: { loading: boolean; fetch: () => Promise<unknown> }
	delete: { submit: (name: string, callbacks?: ResourceCallbacks) => void }
	insert: {
		submit: (values: Partial<TRow>, callbacks?: ResourceCallbacks) => void
	}
	setValue: {
		submit: (values: Partial<TRow>, callbacks?: ResourceCallbacks) => void
	}
	update: (options: Record<string, unknown>) => void
	reload: () => Promise<TRow[] | null>
}

export type SettingsListFilters = Record<string, any> | any[][]

export interface SettingsListResourceOptions {
	doctype: string
	fields: string[]
	searchFields?: string[]
	orderBy?: string
	filters?: SettingsListFilters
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
	hasNextPage: boolean
	loadMore: () => Promise<unknown>
	reload: () => Promise<unknown>
}

export interface SettingsListSource<TRow = Record<string, any>>
	extends SettingsListView<TRow> {
	resource: SettingsListResource<TRow>
	applyFilters: (filters: SettingsListFilters) => Promise<unknown>
	remove: (
		name: string,
		callbacks?: {
			onSuccess?: () => void
			onError?: (error: FrappeResourceError) => void
		}
	) => Promise<unknown>
}

export function useSettingsListResource<TRow = Record<string, any>>(
	options: SettingsListResourceOptions
): SettingsListSource<TRow> {
	const search = ref('')
	const baseFilters = options.filters ?? {}

	const resource = createListResource({
		doctype: options.doctype,
		fields: options.fields,
		orderBy: options.orderBy,
		filters: baseFilters,
		cache: options.cache,
		transform: options.transform,
		pageLength: SETTINGS_PAGE_LENGTH,
		auto: false,
	}) as unknown as SettingsListResource<TRow>

	// Requests are serialised because frappe-ui's resources carry no sequence
	// number: whichever response lands last wins. A Load More issued before a
	// search would otherwise overwrite the search results with unfiltered rows.
	let inFlight: Promise<unknown> = Promise.resolve()
	const enqueue = (run: () => unknown) => {
		const next = inFlight.catch(() => {}).then(() => run())
		inFlight = next
		return next
	}

	const searchFilters = (term: string) => {
		if (!term || !options.searchFields?.length) return []
		return options.searchFields.map((field) => [field, 'like', `%${term}%`])
	}

	// `reload()` rewrites pageLength to the number of rows already loaded
	// whenever start > 0, so narrowing the list after Load More would ask for 26
	// rows in one page and leave paging skewed. Going back to start 0 prevents it.
	const fetchFirstPage = () =>
		enqueue(() => {
			resource.start = 0
			return resource.reload()
		})

	// A cached resource comes back carrying the previous mount's orFilters and
	// start, and createListResource returns it before applying any new option,
	// so the panel would reopen filtered by a search its box no longer shows.
	resource.update({ orFilters: [], filters: baseFilters })
	if (options.auto ?? true) fetchFirstPage()

	watch(search, (term) => {
		resource.update({ orFilters: searchFilters(term) })
		fetchFirstPage()
	})

	const applyFilters = (filters: SettingsListFilters) => {
		resource.update({ filters })
		return fetchFirstPage()
	}

	// The offset moves before the request goes out, so a failed fetch must put
	// it back, or the NEXT Load More silently skips the page that failed.
	// The rejection is swallowed too, since nothing binds a handler to it.
	const loadMore = () =>
		enqueue(async () => {
			const loaded = resource.start
			resource.start = loaded + resource.pageLength
			try {
				return await resource.list.fetch()
			} catch (error) {
				resource.start = loaded
				return undefined
			}
		})

	// frappe-ui's own delete handler refetches with `fetch()` before this
	// callback runs, keeping the current start, so past page one it
	// concatenates and the deleted row stays. Rewind first, so the refetch it starts is a page-one request.
	const remove: SettingsListSource<TRow>['remove'] = (name, callbacks = {}) =>
		enqueue(
			() =>
				new Promise((resolve) => {
					resource.start = 0
					resource.delete.submit(name, {
						onSuccess: () => {
							resolve(resource.reload())
							callbacks.onSuccess?.()
						},
						onError: (error: FrappeResourceError) => {
							callbacks.onError?.(error)
							resolve(undefined)
						},
					})
				})
		)

	const source = reactive({
		resource,
		search,
		rows: computed(() => resource.data || []),
		loading: computed(() => Boolean(resource.list?.loading)),
		hasNextPage: computed(() => Boolean(resource.hasNextPage)),
		loadMore,
		reload: fetchFirstPage,
		applyFilters,
		remove,
	}) as SettingsListSource<TRow>

	const registered = liveLists.get(options.doctype) ?? new Set()
	registered.add(source)
	liveLists.set(options.doctype, registered)
	// A panel that has gone leaves nothing to refetch. Guarded because this is
	// also called outside a component, where there is no scope to dispose.
	if (getCurrentScope()) onScopeDispose(() => registered.delete(source))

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
 * A settings list backed by a whitelisted method rather than a doctype;
 * paging is hand-rolled since createListResource only builds get_list calls.
 * No frappe-ui `cache` key: a remounted panel would otherwise inherit a resource still writing into the unmounted one's state.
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
	const pageLength = options.pageLength ?? SETTINGS_PAGE_LENGTH

	const resource = createResource({
		url: options.method,
		// Settings list methods are reads, which the server serves on GET only.
		method: 'GET',
		makeParams: () => ({
			search: search.value,
			start: requestStart.value,
			...options.params?.(),
		}),
		auto: false,
	}) as unknown as { reload: () => Promise<TRow[] | null> }

	// createResource carries no request sequence and aborts nothing, so two
	// calls in flight both resolve and both append. Each call takes a token,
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
		try {
			data = await resource.reload()
		} catch (error) {
			console.error(error)
		}
		if (token !== requestToken) return
		loading.value = false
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
		hasNextPage,
		// A second click while a page loads would ask for the same offset again.
		loadMore: () => (loading.value ? Promise.resolve() : fetchPage()),
		reload,
	}) as SettingsListView<TRow>

	const key = options.doctype ?? options.method
	const registered = liveLists.get(key) ?? new Set()
	registered.add(source)
	liveLists.set(key, registered)
	if (getCurrentScope()) onScopeDispose(() => registered.delete(source))

	return source
}
