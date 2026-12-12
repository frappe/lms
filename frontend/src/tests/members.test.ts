import { beforeEach, describe, expect, it, vi } from 'vitest'
import { installFrappe, message, methodOf } from './helpers/frappe'
import type { MockRequest } from './helpers/frappe'

// members.ts imports the Members page; these only need to resolve.
vi.mock('@framework/ui/telemetry/index', () => ({}))
vi.mock('@framework/ui/components/Onboarding/index', () => ({}))

import {
	memberError,
	noRoles,
	setMemberRoles,
	setNewMemberRoles,
} from '@/components/Settings/Members/members'

let requests: MockRequest[]
beforeEach(() => {
	;({ requests } = installFrappe(() => message(null)))
})

const body = (req: MockRequest) => JSON.parse(req.data)

describe('member roles', () => {
	it('posts the full set of switched-on roles', async () => {
		await setMemberRoles('ada@example.com', {
			...noRoles(),
			course_creator: true,
		})
		expect(requests[0].method).toBe('POST')
		expect(methodOf(requests[0])).toBe('lms.lms.users.members.set_member_roles')
		expect(body(requests[0])).toEqual({
			member: 'ada@example.com',
			roles: ['LMS Instructor'],
		})
	})

	it('keeps a new member a Student', async () => {
		await setNewMemberRoles('ada@example.com', noRoles())
		expect(body(requests[0]).roles).toEqual(['LMS Student'])
	})
})

describe('a member error', () => {
	it('reads the first server message, else the fallback', () => {
		expect(memberError({ messages: ['Taken'], message: 'Taken' }, 'x')).toBe(
			'Taken'
		)
		expect(memberError(null, 'Unable to add member')).toBe(
			'Unable to add member'
		)
	})
})
