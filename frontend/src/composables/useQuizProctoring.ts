import { computed, ref } from 'vue'
import { toast } from 'frappe-ui'
import { useFrappeGetCall } from '@/data'
import { violationLabel } from '@/utils/proctoring'
import type { StoredViolationRow, ViolationEvent } from '@/types'

interface Options {
	/** False once the attempt is being submitted or has ended: no event counts then. */
	isRecording: () => boolean
	maxViolations: () => number
	secondsIntoAttempt: () => number | undefined
	/** The saved submission, whose stored log is read back after submitting. */
	submission: () => string | undefined
	onLimit: () => void
}

/** The camera, violation count and violation log of one proctored attempt. */
export function useQuizProctoring(options: Options) {
	const isActive = ref(false)
	const cameraReady = ref(false)
	const violationCount = ref(0)
	// Newest first, for the on-screen activity list.
	const violationLog = ref<ViolationEvent[]>([])

	const record = (
		eventType: string,
		severity: ViolationEvent['severity'],
		frame: string | null
	): void => {
		violationLog.value.unshift({
			eventType,
			severity,
			timestamp: new Date().toISOString(),
			frame,
			elapsed: options.secondsIntoAttempt(),
		})
	}

	const handleViolation = (eventType: string, frame: string | null = null) => {
		if (!options.isRecording()) return
		violationCount.value++
		record(eventType, 'violation', frame)
		const remaining = options.maxViolations() - violationCount.value
		if (remaining <= 0) return options.onLimit()
		const label = violationLabel(eventType) || __('Proctoring violation')
		toast.warning(__('{0}. Remaining: {1}').format(label, remaining))
	}

	const handleWarning = (eventType: string, frame: string | null = null) => {
		// Deduplicate consecutive warnings of the same type
		const last = violationLog.value[0]
		if (last?.eventType === eventType && last.severity === 'warning') return
		record(eventType, 'warning', frame)
	}

	// Oldest first: the server derives the stored violation count from this payload, so
	// it ships in the order the events happened. withFrames=false for the pagehide
	// beacon: browsers cap beacon payloads at ~64KB, and base64 stills would drop it.
	const serialiseViolationLog = (withFrames = true): string =>
		JSON.stringify(
			[...violationLog.value]
				.reverse()
				.map(({ frame, ...event }) =>
					withFrames ? { ...event, frame } : event
				)
		)

	// The stored log carries the camera stills as file URLs rather than data: URIs.
	const storedLog = useFrappeGetCall<{ message: StoredViolationRow[] }>(
		() =>
			options.submission()
				? 'lms.lms.quizzes.violations.get_quiz_violation_logs'
				: null,
		() => ({ submission: options.submission() })
	)

	// This attempt's own list first: it carries the time into the attempt, which the
	// stored rows (site-time timestamps) cannot. The stored log stands in without it.
	const summaryLog = computed<ViolationEvent[]>(() =>
		violationLog.value.length
			? violationLog.value
			: (storedLog.data.value?.message ?? []).map((row) => ({
					eventType: row.event_type,
					severity: row.severity,
					timestamp: row.timestamp,
					frame: row.frame,
				}))
	)

	const reset = (): void => {
		isActive.value = false
		cameraReady.value = false
		violationCount.value = 0
		violationLog.value = []
	}

	return {
		isActive,
		cameraReady,
		violationCount,
		violationLog,
		summaryLog,
		handleViolation,
		handleWarning,
		serialiseViolationLog,
		reset,
	}
}
