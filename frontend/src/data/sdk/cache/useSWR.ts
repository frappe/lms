import {
	computed,
	getCurrentScope,
	onScopeDispose,
	reactive,
	shallowRef,
	toValue,
	watch,
	type MaybeRefOrGetter,
} from 'vue'
import { useFrappe } from '../context'
import { hashKey, normalizeKey, type KeyInput, type QueryKey } from './keys'
import { SupersededError } from './store'
import { savePersisted, usePersistedData } from './persist'
import type { FrappeError, SWRConfiguration, SWRResponse } from '../types'

// swrv's defaults, which every composable had before.
const DEFAULTS: SWRConfiguration = {
	dedupingInterval: 2000,
	revalidateOnFocus: true,
	revalidateOnReconnect: true,
	shouldRetryOnError: true,
	errorRetryInterval: 5000,
	errorRetryCount: 5,
}

/** The key with each part unwrapped, or null when it skips. */
function resolveKey(key: KeyInput): string | null {
	const parts = normalizeKey(key)
	return parts ? hashKey(parts.map((part) => toValue(part))) : null
}

// Deep reactive like swrv's data, so pages that edit a fetched row in place re-render.
const asReactive = <T>(value: T): T =>
	value !== null && typeof value === 'object' ? (reactive(value) as T) : value

function onWindow(event: string, listener: () => void) {
	window.addEventListener(event, listener)
	onScopeDispose(() => window.removeEventListener(event, listener))
}

/**
 * Stale-while-revalidate fetch bound to the Frappe app's cache. A key that
 * resolves to `null`, `undefined` or `''`, or `enabled: false`, skips the fetch.
 */
export function useSWR<Data = any, Err = FrappeError>(
	key: MaybeRefOrGetter<KeyInput>,
	fetcher: (key: QueryKey) => Promise<Data>,
	options: SWRConfiguration<Data> = {},
): SWRResponse<Data, Err> {
	if (!getCurrentScope()) {
		throw new Error(
			'[frappe-vue-sdk] composables must be called inside setup() or an effectScope().',
		)
	}
	const { cache, swrConfig, mutate } = useFrappe()
	const config = { ...DEFAULTS, ...swrConfig, ...options }
	const hash = computed(() =>
		toValue(config.enabled) === false ? null : resolveKey(toValue(key)),
	)
	// Parsed from the hash, so a reactive key part cannot change the stored key.
	const currentKey = computed<QueryKey | null>(() =>
		hash.value ? JSON.parse(hash.value) : null,
	)
	const version = shallowRef(0)
	const previous = shallowRef<Data>()
	const entry = () => {
		void version.value
		return currentKey.value ? cache.get<Data>(currentKey.value) : undefined
	}

	const load = (k: QueryKey) => {
		// A refetch deferred past a key change would send the new params under the old key.
		if (hash.value !== hashKey(k)) return Promise.reject(new SupersededError())
		return fetcher(k).then(
			(value) => {
				if (config.persist) void savePersisted(hashKey(k), value)
				config.onSuccess?.(value, k)
				return asReactive(value)
			},
			(error) => {
				config.onError?.(error, k)
				throw error
			},
		)
	}

	let attempts = 0
	let disposed = false
	const shouldRetry = (error: unknown) => {
		const allowed = config.shouldRetryOnError
		const retries = typeof allowed === 'function' ? allowed(error) : allowed
		return retries && !disposed && attempts < (config.errorRetryCount ?? 0)
	}
	async function run(force = false, retry = true): Promise<void> {
		const k = currentKey.value
		if (!k) return
		const options = { force, dedupingInterval: config.dedupingInterval }
		try {
			await cache.fetch(k, () => load(k), options)
			attempts = 0
		} catch (error) {
			if (!retry || error instanceof SupersededError || !shouldRetry(error))
				return
			attempts++
			setTimeout(
				() => {
					if (hash.value === hashKey(k)) void run(true)
				},
				attempts * (config.errorRetryInterval ?? 0),
			)
		}
	}

	watch(
		hash,
		(_, __, onCleanup) => {
			attempts = 0
			version.value++
			if (!currentKey.value) return
			const bump = () => {
				version.value++
				// Cleared or removed, as on logout: show nothing kept from before.
				if (currentKey.value && !cache.get(currentKey.value))
					previous.value = undefined
			}
			onCleanup(
				cache.subscribe(currentKey.value, bump, () => run(false, false)),
			)
			void run()
		},
		{ immediate: true },
	)

	if (config.persist) usePersistedData(cache, currentKey)
	if (typeof window !== 'undefined') {
		if (config.revalidateOnFocus) {
			const onFocus = () => {
				if (document.visibilityState !== 'hidden') void run(false, false)
			}
			onWindow('focus', onFocus)
			document.addEventListener('visibilitychange', onFocus)
			onScopeDispose(() =>
				document.removeEventListener('visibilitychange', onFocus),
			)
		}
		if (config.revalidateOnReconnect)
			onWindow('online', () => void run(true, false))
	}
	if (config.refreshInterval) {
		const timer = setInterval(() => {
			if (!entry()?.error) void run(false, false)
		}, config.refreshInterval)
		onScopeDispose(() => clearInterval(timer))
	}
	onScopeDispose(() => (disposed = true))

	const latest = computed(() => asReactive(entry()?.data))
	watch(latest, (value) => value !== undefined && (previous.value = value), {
		flush: 'sync',
		immediate: true,
	})
	const data = computed(() =>
		latest.value === undefined && config.keepPreviousData
			? previous.value
			: latest.value,
	)
	const isFetching = computed(() => Boolean(entry()?.isFetching))

	return {
		data,
		error: computed(() => entry()?.error as Err | undefined),
		isLoading: computed(() => isFetching.value && entry()?.data === undefined),
		isFetching,
		isValidating: isFetching,
		refresh: () => run(true, false),
		mutate: async (value, opts) =>
			currentKey.value
				? mutate<Data>(currentKey.value, value, opts)
				: undefined,
	}
}
