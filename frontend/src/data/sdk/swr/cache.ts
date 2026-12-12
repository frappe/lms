import { mutate as swrvMutate, SWRVCache } from 'swrv'
import type {
	GlobalMutator,
	KeyMatcher,
	MutatorData,
	MutatorOptions,
	SWRConfiguration,
} from '../types'

/** What the data cache stores: the value tagged with the key it was fetched for. */
export interface Entry<Data> {
	key: string
	value: Data
}

export type Revalidator = () => Promise<void>

/** swrv wraps each cached value with its error and validation state. */
interface CachedState {
	data?: Entry<any>
	error?: unknown
	isValidating?: boolean
}

class KeyedCache<Data> extends SWRVCache<Data> {
	readonly keys = new Set<string>()

	override set(k: string, v: any, ttl: number) {
		super.set(k, v, ttl)
		this.keys.add(this.serializeKey(k))
	}

	override delete(serializedKey: string) {
		super.delete(serializedKey)
		this.keys.delete(serializedKey)
	}
}

/**
 * swrv's three caches plus the revalidators of every mounted composable,
 * scoped to one Frappe app so two apps on a page never share data.
 */
export interface SWRCache {
	data: KeyedCache<CachedState>
	promises: SWRVCache<any>
	refs: SWRVCache<any>
	revalidators: Map<string, Set<Revalidator>>
}

export function createSWRCache(): SWRCache {
	return {
		data: new KeyedCache(),
		promises: new SWRVCache(),
		refs: new SWRVCache(),
		revalidators: new Map(),
	}
}

export function readCache<Data>(
	cache: SWRCache,
	key: string,
): Data | undefined {
	return cache.data.get(key)?.data?.data?.value
}

export function registerRevalidator(
	cache: SWRCache,
	key: string,
	revalidate: Revalidator,
) {
	let set = cache.revalidators.get(key)
	if (!set) {
		set = new Set()
		cache.revalidators.set(key, set)
	}
	set.add(revalidate)
	return () => {
		set.delete(revalidate)
		if (!set.size) cache.revalidators.delete(key)
	}
}

function matchKeys(cache: SWRCache, matcher: KeyMatcher): string[] {
	if (typeof matcher === 'string') return [matcher]
	const keys = new Set([...cache.data.keys, ...cache.revalidators.keys()])
	return [...keys].filter((key) => matcher(key))
}

async function resolveData<Data>(
	data: MutatorData<Data>,
	current: Data | undefined,
): Promise<Data> {
	if (typeof data === 'function') {
		return (data as (current: Data | undefined) => Data | Promise<Data>)(
			current,
		)
	}
	return data
}

export async function writeCache<Data>(
	cache: SWRCache,
	key: string,
	value: Data,
	ttl = 0,
) {
	await swrvMutate(key, { key, value }, cache.data, ttl, cache.refs)
}

export function createGlobalMutate(
	cache: SWRCache,
	config: SWRConfiguration,
): GlobalMutator {
	async function mutateKey<Data>(
		key: string,
		data: MutatorData<Data> | undefined,
		opts: MutatorOptions,
	): Promise<Data | undefined> {
		let value = readCache<Data>(cache, key)
		if (data !== undefined) {
			value = await resolveData(data, value)
			await writeCache(cache, key, value, config.ttl)
		}
		if (opts.revalidate === false) return value
		const revalidators = cache.revalidators.get(key)
		if (revalidators?.size) {
			await Promise.all([...revalidators].map((revalidate) => revalidate()))
			return readCache<Data>(cache, key)
		}
		if (data === undefined) cache.data.delete(key)
		return value
	}

	return async function mutate<Data = any>(
		matcher: KeyMatcher,
		data?: MutatorData<Data>,
		opts: MutatorOptions = {},
	) {
		const results = await Promise.all(
			matchKeys(cache, matcher).map((key) => mutateKey<Data>(key, data, opts)),
		)
		return results[0]
	}
}

export function createPreload(cache: SWRCache, config: SWRConfiguration) {
	return function preload<Data>(key: string, fetcher: () => Promise<Data>) {
		if (cache.promises.get(key)) return
		const promise = fetcher().then((value) => ({ key, value }))
		cache.promises.set(key, promise, config.dedupingInterval ?? 2000)
		swrvMutate(key, promise, cache.data, config.ttl ?? 0, cache.refs).catch(
			() => undefined,
		)
	}
}
