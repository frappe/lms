import { afterEach, describe, expect, it, vi } from 'vitest'

const { plyrOptions } = vi.hoisted(() => ({
	plyrOptions: [] as Record<string, any>[],
}))
vi.mock('plyr', () => ({
	default: class {
		elements = {}
		constructor(_video: Element, options: Record<string, any>) {
			plyrOptions.push(options)
		}
		on() {}
	},
}))
vi.mock('@/utils/videoSkipGuard', () => ({ guardPlayerSkips: () => {} }))

import '@/translation'
import { enablePlyr } from '@/utils/plyr'

afterEach(() => {
	delete (window as any).translatedMessages
	document.body.innerHTML = ''
	plyrOptions.length = 0
	vi.useRealTimers()
})

// #2578: the lesson player passed Plyr no i18n, so its controls stayed English.
describe('the lesson video player', () => {
	it('labels its controls in the learner language', async () => {
		;(window as any).translatedMessages = {
			Settings: 'Configuración',
			Speed: 'Velocidad',
			'{currentTime} of {duration}': '{currentTime} de {duration}',
		}
		document.body.innerHTML = '<video class="video-player"></video>'
		vi.useFakeTimers()

		const ready = enablePlyr()
		await vi.advanceTimersByTimeAsync(500)
		await ready

		expect(plyrOptions[0].i18n).toMatchObject({
			settings: 'Configuración',
			speed: 'Velocidad',
			seekLabel: '{currentTime} de {duration}',
			play: 'Play',
		})
	})
})
