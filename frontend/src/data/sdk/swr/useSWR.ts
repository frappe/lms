import { computed, getCurrentScope, onScopeDispose, toValue, watch } from 'vue'
import useSWRV from 'swrv'
import type { IConfig } from 'swrv'
import { runInFrappeContext, useFrappe } from '../context'
import { registerRevalidator, type Entry } from './cache'
import { savePersisted, usePersistedData } from './persist'
import type {
	FrappeError,
	MaybeKey,
	MutatorData,
	MutatorOptions,
	SWRConfiguration,
	SWRResponse,
} from '../types'

function toSwrvConfig(config: SWRConfiguration): IConfig {
	const swrv: IConfig = {}
	const keys = [
		'refreshInterval',
		'dedupingInterval',
		'ttl',
		'revalidateOnFocus',
		'revalidateDebounce',
		'shouldRetryOnError',
		'errorRetryInterval',
		'errorRetryCount',
		'isOnline',
		'isDocumentVisible',
	] as const
	for (const key of keys) {
		if (config[key] !== undefined) (swrv as any)[key] = config[key]
	}
	return swrv
}

/**
 * Stale-while-revalidate fetch bound to the Frappe app's cache. A key that
 * resolves to `null`, `undefined` or `''` skips the fetch.
 */
export function useSWR<Data = any, Err = FrappeError>(
	key: MaybeKey,
	fetcher: (key: string) => Promise<Data>,
	options: SWRConfiguration<Data> = {},
): SWRResponse<Data, Err> {
	if (!getCurrentScope()) {
		throw new Error(
			'[frappe-vue-sdk] composables must be called inside setup() or an effectScope().',
		)
	}
	const frappe = useFrappe()
	const config: SWRConfiguration<Data> = { ...frappe.swrConfig, ...options }
	const currentKey = computed(() => toValue(key) || null)

	const swr = runInFrappeContext(() =>
		useSWRV<Entry<Data>, Err>(
			currentKey,
			async (k: string) => {
				try {
					const value = await fetcher(k)
					if (config.persist) void savePersisted(k, value)
					config.onSuccess?.(value, k)
					return { key: k, value }
				} catch (err) {
					config.onError?.(err, k)
					throw err
				}
			},
			toSwrvConfig(config),
		),
	)

	const revalidate = async () => {
		if (currentKey.value) await swr.mutate()
	}

	let unregister: (() => void) | undefined
	watch(
		currentKey,
		(k) => {
			unregister?.()
			unregister = k
				? registerRevalidator(frappe.cache, k, revalidate)
				: undefined
		},
		{ immediate: true },
	)

	if (config.persist) usePersistedData(frappe.cache, currentKey, config.ttl)

	const onReconnect = () => void revalidate()
	const listensForReconnect =
		config.revalidateOnReconnect !== false && typeof window !== 'undefined'
	if (listensForReconnect) window.addEventListener('online', onReconnect)

	onScopeDispose(() => {
		unregister?.()
		if (listensForReconnect) window.removeEventListener('online', onReconnect)
	})

	const data = computed(() => {
		const entry = swr.data.value
		if (!entry) return undefined
		if (entry.key === currentKey.value || config.keepPreviousData) {
			return entry.value
		}
		return undefined
	})

	const mutate = async (data?: MutatorData<Data>, opts?: MutatorOptions) => {
		const k = currentKey.value
		if (!k) return undefined
		return frappe.mutate<Data>(k, data, opts)
	}

	return {
		data,
		error: computed(() =>
			currentKey.value ? (swr.error.value ?? undefined) : undefined,
		),
		isLoading: computed(() => Boolean(currentKey.value) && swr.isLoading.value),
		isValidating: computed(
			() => Boolean(currentKey.value) && swr.isValidating.value,
		),
		mutate,
	}
}
