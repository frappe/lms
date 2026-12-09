import type { BillingTrial } from '@frappe/cloud-sdk'
import { getBilling } from '@frappe/cloud-sdk/api'
import { computed, ref, watch, type ComputedRef } from 'vue'
import { hasCloudSettings } from '@/composables/cloudSettings'
import { useTelemetry } from '@framework/ui/telemetry/index'

interface CachedTrial {
	trial: BillingTrial | null
	fetchedAt: number
}

const CACHE_MS = 3 * 60 * 60 * 1000
const CACHE_KEY = 'lms-trial-card'

function readCache(): CachedTrial | null {
	try {
		return JSON.parse(localStorage.getItem(CACHE_KEY) ?? 'null')
	} catch {
		return null
	}
}

const isFresh = (cached: CachedTrial | null): boolean =>
	!!cached && Date.now() - cached.fetchedAt < CACHE_MS

async function loadTrial(): Promise<BillingTrial | null> {
	const { trial } = await getBilling()
	const cached: CachedTrial = { trial: trial ?? null, fetchedAt: Date.now() }
	try {
		localStorage.setItem(CACHE_KEY, JSON.stringify(cached))
	} catch {
		// storage blocked, the next load fetches again
	}
	return cached.trial
}

// Overlapping callers share one request
let pending: Promise<BillingTrial | null> | null = null
function fetchTrial(): Promise<BillingTrial | null> {
	pending ??= loadTrial().finally(() => (pending = null))
	return pending
}

// Shared, so Settings can refresh it while no card is mounted
const trial = ref<BillingTrial | null>(null)
// Once billing has answered, the cache can only be as new, or older
let fetched = false

// A stale trial stays on screen if the refresh fails
export function refreshTrial(): Promise<void> {
	if (!hasCloudSettings()) return Promise.resolve()
	return fetchTrial()
		.then((value) => {
			trial.value = value
			fetched = true
		})
		.catch(() => {})
}

// The card cannot be closed: a trial site sees it until the site is on a paid plan
export function useTrialCard(): {
	trial: ComputedRef<BillingTrial | null>
} {
	// The user info that carries this loads after the sidebar mounts
	const enabled = computed(hasCloudSettings)
	const cached = readCache()
	if (cached && !fetched) trial.value = cached.trial

	watch(
		enabled,
		(on) => {
			if (on && !isFresh(cached)) refreshTrial()
		},
		{ immediate: true }
	)

	const visibleTrial = computed(() => (enabled.value ? trial.value : null))

	return { trial: visibleTrial }
}

/** True during a running trial; feedback goes through Pulse, so it needs telemetry on. */
export function useCanSendTrialFeedback(): ComputedRef<boolean> {
	const { trial } = useTrialCard()
	const telemetry = useTelemetry()
	return computed(
		() => !!trial.value && trial.value.state !== 'Ended' && telemetry.isEnabled
	)
}
