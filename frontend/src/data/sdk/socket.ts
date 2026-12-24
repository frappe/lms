import { io, type Socket } from 'socket.io-client'
import type { TokenParams } from './types'

export interface SocketOptions {
	url?: string
	siteName?: string
	socketPort?: string
	tokenParams?: TokenParams
}

/**
 * The socket.io endpoint, namespaced by site. Frappe's realtime server rejects
 * a namespace that is not the site name (realtime/middlewares/authenticate.js).
 */
export function getSocketURL({
	url,
	siteName,
	socketPort,
}: SocketOptions): string {
	let base: string
	if (url) {
		const parsed = new URL(url)
		parsed.port = socketPort ?? ''
		parsed.pathname = '/'
		parsed.search = ''
		parsed.hash = ''
		base = parsed.toString()
	} else {
		const { protocol, hostname, port } = window.location
		const portSuffix = port ? `:${socketPort ?? '9000'}` : ''
		base = `${protocol}//${hostname}${portSuffix}/`
	}
	return siteName ? `${base}${siteName}` : base
}

export function resolveSiteName(url?: string, siteName?: string) {
	if (siteName) return siteName
	if (url) return new URL(url).hostname
	return undefined
}

function readToken(tokenParams?: TokenParams) {
	if (!tokenParams?.useToken || !tokenParams.token) return undefined
	return tokenParams.token()
}

/**
 * Connects once the token is known, and re-reads it before every reconnect
 * attempt so a refreshed token is sent. A synchronous getter applies to the
 * attempt that is starting; an async one applies from the next attempt.
 */
export function createSocket(options: SocketOptions): Socket {
	const siteName = resolveSiteName(options.url, options.siteName)
	const useToken = Boolean(options.tokenParams?.useToken)
	const baseHeaders: Record<string, string> = siteName
		? { 'X-Frappe-Site-Name': siteName }
		: {}

	const socket = io(getSocketURL({ ...options, siteName }), {
		autoConnect: false,
		withCredentials: !useToken,
		extraHeaders: baseHeaders,
	})

	const setToken = (token: string | undefined) => {
		socket.io.opts.extraHeaders = token
			? {
					...baseHeaders,
					Authorization: `${options.tokenParams!.type} ${token}`,
				}
			: baseHeaders
	}

	const refreshToken = (): Promise<void> => {
		const token = readToken(options.tokenParams)
		if (typeof token === 'string' || token === undefined) {
			setToken(token)
			return Promise.resolve()
		}
		return token.then(setToken)
	}

	socket.io.on('reconnect_attempt', () => {
		refreshToken().catch((err) => {
			console.error('[frappe-vue-sdk] could not refresh the socket token', err)
		})
	})

	refreshToken().then(
		() => socket.connect(),
		(err) => {
			console.error('[frappe-vue-sdk] socket not connected: no token', err)
		},
	)

	return socket
}
