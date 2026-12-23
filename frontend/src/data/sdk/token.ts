import type { TokenParams } from './types'

/** `<type> <token>` for the current token, or undefined when token auth is off. */
export async function getAuthorizationHeader(
	tokenParams?: TokenParams,
): Promise<string | undefined> {
	if (!tokenParams?.useToken || !tokenParams.token) return undefined
	const token = await tokenParams.token()
	return token ? `${tokenParams.type} ${token}` : undefined
}
