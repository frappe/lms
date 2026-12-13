import { beforeEach, describe, expect, it } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { useSettings } from '@/stores/settings'
import { installFrappe, message, methodOf } from './helpers/frappe'

const PROGRAMS = 'lms.lms.doctype.lms_program.lms_program.get_programs'
const SIDEBAR = 'lms.lms.sidebar.get_sidebar_settings'

describe('settings store loads on first ask', () => {
	beforeEach(() => setActivePinia(createPinia()))

	it('resolves loadPrograms and loadSidebarSettings with the answer', async () => {
		const programs = { enrolled: [], published: [{ name: 'P-1' }] }
		installFrappe((req) => {
			if (methodOf(req) === PROGRAMS) return message(programs)
			if (methodOf(req) === SIDEBAR) return message({ courses: 1 })
			return message(null)
		})
		const store = useSettings()
		expect(await store.loadPrograms()).toEqual(programs)
		expect(await store.loadSidebarSettings()).toEqual({ courses: 1 })
	})

	it('settles loadPrograms with no data when the read fails', async () => {
		installFrappe((req) =>
			methodOf(req) === PROGRAMS ? { status: 500, data: {} } : message(null)
		)
		expect(await useSettings().loadPrograms()).toBeNull()
	})
})
