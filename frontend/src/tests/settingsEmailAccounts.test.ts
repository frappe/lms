/**
 * Email Account is a System Manager doctype, so its settings page is shown to
 * System Managers only, Moderators included or not.
 */
import { describe, expect, it, vi } from 'vitest'

vi.hoisted(() => {
	// The tree imports every settings page; one reaches plyr, which touches
	// matchMedia at import time.
	window.matchMedia ??= (() => ({
		matches: false,
		addEventListener: () => {},
		removeEventListener: () => {},
	})) as unknown as typeof window.matchMedia
})

vi.stubGlobal('__', (s: string) => s)
vi.mock('@framework/ui/telemetry/index', () => ({}))
vi.mock('@framework/ui/components/Onboarding/index', () => ({}))

const user = vi.hoisted(() => ({ data: {} as Record<string, boolean> }))
vi.mock('@/stores/user', () => ({
	usersStore: () => ({ userResource: user }),
}))

import { settingsTree } from '@/components/Settings/settings'

const emailAccounts = settingsTree
	.flatMap((group) => group.items)
	.find((item) => item.slug === 'email-accounts')!

describe('the Email Accounts settings page', () => {
	it('is shown to a System Manager', () => {
		user.data = { is_moderator: true, is_system_manager: true }
		expect(emailAccounts.condition?.()).toBe(true)
	})

	it('is hidden from a Moderator who is not a System Manager', () => {
		user.data = { is_moderator: true, is_system_manager: false }
		expect(emailAccounts.condition?.()).toBe(false)
	})
})
