/**
 * The sidebar trial card stays on screen for a site on trial: there is no way to close it,
 * and a collapsed sidebar shows an upgrade button instead. A site that is not on a trial
 * (a paid site) gets nothing.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import type { BillingTrial } from '@frappe/cloud-sdk'

const { openSettings, capture, cloud, billing } = vi.hoisted(() => ({
	openSettings: vi.fn(),
	capture: vi.fn(),
	cloud: { enabled: true },
	billing: { trial: null as unknown },
}))

vi.mock('@/utils', () => ({ openSettings }))
vi.mock('@framework/ui/telemetry/index', () => ({ useTelemetry: () => ({ capture }) }))
vi.mock('@/composables/cloudSettings', () => ({ hasCloudSettings: () => cloud.enabled }))
vi.mock('@frappe/cloud-sdk/api', () => ({
	getBilling: () => Promise.resolve({ trial: billing.trial }),
}))

vi.stubGlobal('__', (text: string, values?: string[]) =>
	(values ?? []).reduce((out, value, i) => out.replace(`{${i}}`, value), text)
)

const activeTrial: BillingTrial = {
	state: 'Active',
	ends_on: '2026-12-07',
	days_left: 7,
	deletes_on: null,
}

let wrapper: VueWrapper | null = null

async function mountCard(trial: BillingTrial | null, collapsed = false) {
	billing.trial = trial
	vi.resetModules()
	const { default: TrialCard } = await import('@/components/Sidebar/TrialCard.vue')
	wrapper = mount(TrialCard, { props: { collapsed }, attachTo: document.body })
	await flushPromises()
	return wrapper
}

beforeEach(() => {
	localStorage.clear()
	cloud.enabled = true
	openSettings.mockClear()
	capture.mockClear()
})

afterEach(() => {
	wrapper?.unmount()
	wrapper = null
})

describe('TrialCard', () => {
	it('shows the trial with no way to close it', async () => {
		const wrapper = await mountCard(activeTrial)
		expect(wrapper.text()).toContain('Your trial ends in 7 days')
		expect(wrapper.find('[aria-label="Dismiss"]').exists()).toBe(false)
	})

	it('still shows on a site where it was closed before this change', async () => {
		localStorage.setItem('lms-trial-card-dismissed-at', String(Date.now()))
		const wrapper = await mountCard(activeTrial)
		expect(wrapper.text()).toContain('Your trial ends in 7 days')
	})

	it('cannot be closed while over the spending limit either', async () => {
		const wrapper = await mountCard({ ...activeTrial, held: true })
		expect(wrapper.text()).toContain('Your plan is over your spending limit')
		expect(wrapper.find('[aria-label="Dismiss"]').exists()).toBe(false)
	})

	it('shows nothing on a site that is not on a trial', async () => {
		const wrapper = await mountCard(null)
		expect(wrapper.html()).toBe('<!--v-if-->')
	})

	it('shows nothing where Frappe Cloud settings are not available', async () => {
		cloud.enabled = false
		const wrapper = await mountCard(activeTrial)
		expect(wrapper.html()).toBe('<!--v-if-->')
	})

	it('shows an upgrade button in a collapsed sidebar that opens Billing', async () => {
		const wrapper = await mountCard(activeTrial, true)
		const button = wrapper.find('button[aria-label="Choose a plan"]')
		expect(button.exists()).toBe(true)
		await button.trigger('click')
		expect(openSettings).toHaveBeenCalledWith('cloud-billing')
		expect(capture).toHaveBeenCalledWith('upgrade_plan_from_trial_banner')
	})
})
