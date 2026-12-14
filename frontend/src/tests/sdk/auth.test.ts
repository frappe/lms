import { afterEach, describe, expect, it } from 'vitest'
import { useFrappeAuth } from '@/data/sdk'
import { flush, setup, waitFor } from './helpers'

const URL = 'https://site.test'

function clearCookies() {
	for (const cookie of document.cookie.split(';')) {
		const name = cookie.split('=')[0]?.trim()
		if (name)
			document.cookie = `${name}=; expires=Thu, 01 Jan 1970 00:00:00 GMT`
	}
}

describe('useFrappeAuth', () => {
	afterEach(clearCookies)

	it('fetches the user with token auth', async () => {
		const { result, requests } = setup(
			() => useFrappeAuth(),
			() => ({ data: { message: 'a@b.c' } }),
			{
				url: URL,
				tokenParams: { useToken: true, token: () => 't', type: 'Bearer' },
			},
		)
		await waitFor(() => result.currentUser.value === 'a@b.c')
		expect(result.isLoading.value).toBe(false)
		expect(requests[0]!.url).toBe(
			`${URL}/api/method/frappe.auth.get_logged_user`,
		)
		expect(requests[0]!.headers.Authorization).toBe('Bearer t')
	})

	it('does not fetch without a user_id cookie', async () => {
		const { result, requests } = setup(
			() => useFrappeAuth(),
			() => ({ data: { message: 'a@b.c' } }),
		)
		await flush()
		expect(requests).toHaveLength(0)
		expect(result.currentUser.value).toBeUndefined()
		expect(result.isLoading.value).toBe(false)
	})

	it('fetches when the user_id cookie names a user, and logs out', async () => {
		document.cookie = 'user_id=a%40b.c'
		const { result, requests } = setup(
			() => useFrappeAuth(),
			(req) =>
				req.url.endsWith('/logout')
					? { data: {} }
					: { data: { message: 'a@b.c' } },
		)
		await waitFor(() => result.currentUser.value === 'a@b.c')
		document.cookie = 'user_id=Guest'
		await result.logout()
		expect(result.currentUser.value).toBeUndefined()
		expect(requests.map((r) => r.url)).toEqual([
			'/api/method/frappe.auth.get_logged_user',
			'/api/method/logout',
		])
	})

	it('logs in and starts tracking the user from the cookie', async () => {
		const { result, requests } = setup(
			() => useFrappeAuth(),
			(req) => {
				if (req.url.endsWith('/login')) {
					document.cookie = 'user_id=new%40b.c'
					return { data: { message: 'Logged In', full_name: 'New' } }
				}
				return { data: { message: 'new@b.c' } }
			},
		)
		const response = await result.login({ username: 'new@b.c', password: 'x' })
		expect(response.full_name).toBe('New')
		expect(JSON.parse(requests[0]!.data)).toMatchObject({
			usr: 'new@b.c',
			pwd: 'x',
		})
		await waitFor(() => result.currentUser.value === 'new@b.c')
	})

	it('drops the user when the session is no longer valid', async () => {
		document.cookie = 'user_id=a%40b.c'
		const { result } = setup(
			() => useFrappeAuth(),
			() => ({ status: 403, data: { exc_type: 'PermissionError' } }),
		)
		await flush(10)
		expect(result.currentUser.value).toBeUndefined()
		expect(result.isLoading.value).toBe(false)
	})
})
