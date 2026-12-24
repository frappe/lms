import { beforeEach, describe, expect, it } from 'vitest'
import { flushPromises } from '@vue/test-utils'
import { installFrappe, message, methodOf } from './helpers/frappe'
import type { MockRequest } from './helpers/frappe'
import { settingsDocument } from '@/composables/useSettingsSource'

let requests: MockRequest[]
const DOC = { doctype: 'LMS Coupon', name: 'C1', code: 'SAVE20', enabled: 1 }

beforeEach(() => {
	;({ requests } = installFrappe((req) =>
		methodOf(req) === 'frappe.client.set_value'
			? message({ ...DOC, ...JSON.parse(req.data).fieldname })
			: message(DOC)
	))
})

describe('settingsDocument', () => {
	it('loads through frappe.client.get and is clean', async () => {
		const document = settingsDocument('LMS Coupon', 'C1')
		await flushPromises()
		expect(requests[0].method).toBe('GET')
		expect(methodOf(requests[0])).toBe('frappe.client.get')
		expect(document.doc).toEqual(DOC)
		expect(document.isDirty).toBe(false)
	})

	it('saves only the changed fields, and is clean after', async () => {
		const document = settingsDocument('LMS Coupon', 'C2')
		await flushPromises()
		document.doc!.enabled = 0
		expect(document.isDirty).toBe(true)

		await document.save.submit()
		const save = requests.at(-1)!
		expect([save.method, methodOf(save)]).toEqual([
			'POST',
			'frappe.client.set_value',
		])
		expect(JSON.parse(save.data)).toEqual({
			doctype: 'LMS Coupon',
			name: 'C2',
			fieldname: { enabled: 0 },
		})
		expect(document.isDirty).toBe(false)
	})

	it('sends nothing when nothing changed', async () => {
		const document = settingsDocument('LMS Coupon', 'C3')
		await flushPromises()
		const before = requests.length
		await document.save.submit()
		expect(requests.length).toBe(before)
	})

	it('hands every asker the same copy, refetched', async () => {
		const first = settingsDocument('LMS Coupon', 'C4')
		await flushPromises()
		const second = settingsDocument('LMS Coupon', 'C4')
		await flushPromises()
		expect(second).toBe(first)
		expect(requests.filter((req) => req.method === 'GET')).toHaveLength(2)
	})
})
