import { useFrappe } from '../context'

/** The app's cache controls, mirroring SWR's `useSWRConfig()`. */
export function useSWRConfig() {
	const { mutate, preload, cache, swrConfig } = useFrappe()
	return { mutate, preload, cache, config: swrConfig }
}
