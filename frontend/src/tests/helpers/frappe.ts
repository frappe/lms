import { afterEach } from 'vitest'
import { createApp } from 'vue'
import type { App } from 'vue'
import { createFrappe, FrappeVue } from '@/data/sdk'
import type { FrappeConfig, FrappeVueOptions } from '@/data/sdk'
import { mockServer } from '../sdk/helpers'
import type { MockRequest, MockResponse } from '../sdk/helpers'

export type { MockRequest, MockResponse }
export type Respond = (
	req: MockRequest
) => MockResponse | Promise<MockResponse> | undefined

const apps: App[] = []
afterEach(() => {
	apps.splice(0).forEach((app) => app.unmount())
})

/**
 * Installs the SDK on a mounted app, as main.js does, with the network replaced
 * by `respond`. Code outside a component (stores, utils) then finds it, and a
 * component mounted with `plugins: [[FrappeVue, frappe]]` uses the same one.
 * Unmounted after each test.
 */
export function installFrappe(
	respond: Respond = () => undefined,
	options: FrappeVueOptions = {}
): { frappe: FrappeConfig; requests: MockRequest[] } {
	const frappe = createFrappe({
		enableSocket: false,
		...options,
		swrConfig: {
			revalidateOnFocus: false,
			shouldRetryOnError: false,
			...options.swrConfig,
		},
	})
	const requests = mockServer(frappe, respond)
	const app = createApp({ render: () => null })
	app.use(FrappeVue, frappe)
	app.mount(document.createElement('div'))
	apps.push(app)
	return { frappe, requests }
}

/** `{ message }`, the body a whitelisted method answers with. */
export const message = (value: unknown): MockResponse => ({
	data: { message: value },
})

/** The name of the whitelisted method a request called. */
export const methodOf = (req: MockRequest): string =>
	req.url.replace(/^.*\/api\/method\//, '')
