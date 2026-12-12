import type { FrappeApp } from 'frappe-js-sdk'
import type { TokenParams } from './types'

/** `<type> <token>` for the current token, or undefined when token auth is off. */
export async function getAuthorizationHeader(
	tokenParams?: TokenParams,
): Promise<string | undefined> {
	if (!tokenParams?.useToken || !tokenParams.token) return undefined
	const token = await tokenParams.token()
	return token ? `${tokenParams.type} ${token}` : undefined
}

/**
 * frappe-js-sdk reads its token synchronously, so an async getter would be
 * sent as "[object Promise]". The app is created without token params and this
 * interceptor awaits the getter on every request instead.
 */
export function applyTokenAuth(
	axios: FrappeApp['axios'],
	tokenParams?: TokenParams,
) {
	axios.defaults.withCredentials = !tokenParams?.useToken
	axios.interceptors.request.use(async (config) => {
		const authorization = await getAuthorizationHeader(tokenParams)
		if (authorization) config.headers.set('Authorization', authorization)
		return config
	})
}
