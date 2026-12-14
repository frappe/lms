import {
	hasInjectionContext,
	inject,
	onScopeDispose,
	provide,
	type App,
	type InjectionKey,
	type Plugin,
} from 'vue'
import { FrappeApp } from 'frappe-js-sdk'
import { createGlobalMutate, createPreload } from './cache'
import { createQueryCache } from './cache/store'
import { createSocket, resolveSiteName } from './socket'
import { applyTokenAuth } from './token'
import { applyReadableErrors } from './errors'
import type { Socket } from 'socket.io-client'
import type { FrappeConfig, FrappeVueOptions, SWRConfiguration } from './types'

export const FrappeContextKey: InjectionKey<FrappeConfig> =
	Symbol.for('frappe-vue-sdk')

// Sockets createFrappe opened, so only those are disconnected on unmount.
const ownedSockets = new WeakSet<Socket>()

// What the FrappeVue plugin installed, for code outside a component: stores and utils.
let installed: { app: App; frappe: FrappeConfig } | null = null

function openSocket(options: FrappeVueOptions, url: string) {
	const socket = createSocket({
		url: url || undefined,
		siteName: options.siteName,
		socketPort: options.socketPort,
		tokenParams: options.tokenParams,
	})
	ownedSockets.add(socket)
	return socket
}

/** Builds the clients, cache and socket for one Frappe site. */
export function createFrappe(options: FrappeVueOptions = {}): FrappeConfig {
	const url = (options.url ?? '').replace(/\/+$/, '')
	const enableSocket = Boolean(options.socket) || (options.enableSocket ?? true)
	const swrConfig: SWRConfiguration = { ...options.swrConfig }
	const headers = options.siteName
		? { 'X-Frappe-Site-Name': options.siteName, ...options.customHeaders }
		: options.customHeaders
	const app = new FrappeApp(url, undefined, undefined, headers)
	applyTokenAuth(app.axios, options.tokenParams)
	applyReadableErrors(app.axios)
	const cache = createQueryCache()

	return {
		url,
		tokenParams: options.tokenParams,
		siteName: resolveSiteName(url || undefined, options.siteName),
		app,
		auth: app.auth(),
		db: app.db(),
		call: app.call(),
		file: app.file(),
		socket:
			options.socket ?? (enableSocket ? openSocket(options, url) : undefined),
		enableSocket,
		socketPort: options.socketPort,
		swrConfig,
		cache,
		mutate: createGlobalMutate(cache),
		preload: createPreload(cache, swrConfig),
		onError: options.onError,
	}
}

function disconnectOwnedSocket(frappe: FrappeConfig) {
	if (frappe.socket && ownedSockets.has(frappe.socket))
		frappe.socket.disconnect()
}

function isFrappeConfig(
	value: FrappeVueOptions | FrappeConfig,
): value is FrappeConfig {
	return 'db' in value && 'cache' in value
}

/**
 * Vue plugin: `app.use(FrappeVue, { url, tokenParams })`. Makes every
 * composable in the app talk to that site.
 */
export const FrappeVue: Plugin<[(FrappeVueOptions | FrappeConfig)?]> = {
	install(app: App, options: FrappeVueOptions | FrappeConfig = {}) {
		const frappe = isFrappeConfig(options) ? options : createFrappe(options)
		app.provide(FrappeContextKey, frappe)
		app.config.globalProperties.$frappe = frappe
		installed = { app, frappe }
		app.onUnmount?.(() => {
			disconnectOwnedSocket(frappe)
			if (installed?.app === app) installed = null
		})
	},
}

/**
 * The plugin's equivalent for one component subtree, called inside setup().
 * Pass an existing config to share its cache and socket.
 */
export function provideFrappe(
	options: FrappeVueOptions | FrappeConfig = {},
): FrappeConfig {
	const owned = !isFrappeConfig(options)
	const frappe = isFrappeConfig(options) ? options : createFrappe(options)
	provide(FrappeContextKey, frappe)
	if (owned) onScopeDispose(() => disconnectOwnedSocket(frappe))
	return frappe
}

/** The provided config, or outside a component the one the FrappeVue plugin installed. */
export function useFrappe(): FrappeConfig {
	const provided = hasInjectionContext() ? inject(FrappeContextKey, null) : null
	const frappe = provided ?? installed?.frappe
	if (!frappe) {
		throw new Error(
			'[frappe-vue-sdk] no Frappe app found. Install the FrappeVue plugin or call provideFrappe() in a parent component.',
		)
	}
	return frappe
}

declare module 'vue' {
	interface ComponentCustomProperties {
		$frappe: FrappeConfig
	}
}
