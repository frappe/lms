import { afterEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { FrappeVue } from '@/data'
import { installFrappe, message, methodOf } from './helpers/frappe'
import type { Respond } from './helpers/frappe'

const toast = vi.hoisted(() => ({
	info: vi.fn(),
	success: vi.fn(),
	error: vi.fn(),
}))
vi.mock('frappe-ui', async (importOriginal) => ({
	...(await importOriginal<typeof import('frappe-ui')>()),
	toast,
}))

// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import AiConnect from '@/components/AI/AiConnect.vue'
import { speechProviders } from '@/composables/useSpeech'
import { CHECK_REWRITTEN, rewriteCheck } from '@/utils/checkRewrite'

const AI = 'lms.lms.ai.api'
const byMethod =
	(answers: Record<string, unknown>): Respond =>
	(req) =>
		message(answers[methodOf(req).replace(`${AI}.`, '')])

afterEach(() => vi.useRealTimers())

describe('connecting an AI provider', () => {
	it('lists the providers, then shows why a key was refused', async () => {
		const { frappe, requests } = installFrappe(
			byMethod({
				ai_providers: [{ name: 'openai', label: 'OpenAI' }],
				connect_ai: { ok: false, message: 'Invalid key' },
			})
		)
		const wrapper = mount(AiConnect, {
			global: { plugins: [[FrappeVue, frappe]] },
		})
		await flushPromises()
		const vm = wrapper.vm as any
		expect(vm.providerOptions).toEqual([{ label: 'OpenAI', value: 'openai' }])
		vm.apiKey = ' sk-1 '
		await vm.submit()
		expect(requests.map((req) => [req.method, methodOf(req)])).toEqual([
			['GET', `${AI}.ai_providers`],
			['POST', `${AI}.connect_ai`],
		])
		expect(JSON.parse(requests[1].data)).toMatchObject({
			provider: 'openai',
			api_key: 'sk-1',
		})
		expect(vm.error).toBe('Invalid key')
		expect(wrapper.emitted('connected')).toBeUndefined()
	})
})

describe('the hosted voices', () => {
	it('are asked for once, through GET', async () => {
		const { requests } = installFrappe(
			byMethod({ speech_providers: ['kokoro'] })
		)
		expect(await speechProviders()).toEqual(['kokoro'])
		expect(await speechProviders()).toEqual(['kokoro'])
		expect(requests.map((req) => [req.method, methodOf(req)])).toEqual([
			['GET', `${AI}.speech_providers`],
		])
	})
})

describe('rewriting a check', () => {
	it('follows the rewrite until the questions are ready', async () => {
		vi.useFakeTimers()
		const { requests } = installFrappe(
			byMethod({
				rewrite_check_questions: 'S-1',
				check_questions_state: { running: false, error: null },
			})
		)
		const heard = vi.fn()
		window.addEventListener(CHECK_REWRITTEN, heard)
		await rewriteCheck({ name: 'L-1', course: 'C-1' })
		await vi.advanceTimersByTimeAsync(2000)
		window.removeEventListener(CHECK_REWRITTEN, heard)
		expect(
			requests.map((req) => [req.method, methodOf(req), JSON.parse(req.data)])
		).toEqual([
			['POST', `${AI}.rewrite_check_questions`, { lesson: 'L-1' }],
			['POST', `${AI}.check_questions_state`, { session: 'S-1' }],
		])
		expect(toast.success).toHaveBeenCalled()
		expect(heard).toHaveBeenCalledOnce()
	})
})
