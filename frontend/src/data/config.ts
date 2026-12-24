import type { SWRConfiguration } from './sdk'

/**
 * How LMS reads behave, matching createResource: fetch once, never retry or
 * refetch on focus, and keep the last data while new params load.
 */
export const swrConfig: SWRConfiguration = {
	revalidateOnFocus: false,
	revalidateOnReconnect: false,
	shouldRetryOnError: false,
	keepPreviousData: true,
}
