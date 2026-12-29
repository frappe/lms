import { computed, reactive } from 'vue'
import { useFrappeCache, useFrappeQuery } from '@/data'
import { batchDetailsQuery } from '@/data/queries/batches'
import type { FrappeError } from '@/data'
import type { RouteLocationRaw, Router } from 'vue-router'
import { openFormRoute } from '@/composables/useFormRoute'

/** Route names of the three forms `BatchDetail` hosts, plus the page itself. */
export type BatchRouteName =
	| 'BatchDetail'
	| 'BulkCertificates'
	| 'NewLiveClass'
	| 'NewAnnouncement'
	| 'NewBatchCourse'
	| 'NewAssessment'
	| 'NewBatchStudent'
	| 'NewBatchEmailTemplate'

/**
 * The one place a batch-form route location is built.
 *
 * `hash` is the load-bearing argument (design doc C2). `BatchDetail` keeps the
 * active tab in `route.hash` and *pushes* on tab change, so a location that
 * dropped the hash would re-render the page on tab 0 — behind the form on the
 * way in, and in place of the tab the user came from on the way out. Both
 * directions go through here so neither can drift from the other.
 */
export function batchRouteLocation(
	name: BatchRouteName,
	batchName: string,
	hash: string
): RouteLocationRaw {
	return { name, params: { batchName }, hash }
}

/** Opens one of BatchDetail's child forms, pushing exactly one history entry. */
export function openBatchForm(
	router: Router,
	name: BatchRouteName,
	batchName: string,
	hash: string
): Promise<unknown> {
	return openFormRoute(router, batchRouteLocation(name, batchName, hash))
}

/**
 * The subset of `lms.lms.batches.details.get_batch_details` the three routed batch forms
 * read. It is deliberately partial — the endpoint returns the whole LMS Batch
 * doc plus these extras, and nothing here should imply otherwise.
 */
export type BatchDetails = {
	name: string
	title?: string
	published?: number
	certification?: number
	paid_batch?: number
	/** Formatted by the endpoint; only set for a paid batch not yet started. */
	price?: string
	/** Not on a plain `LMS Batch` fetch — assembled by the endpoint. The
	 * students themselves are never sent: their names are login emails. */
	student_count?: number
	is_student?: boolean
	/** Per-batch, unlike the session-wide `user.data.is_instructor`: a tagged
	 * instructor/evaluator on THIS batch, or a Moderator. */
	can_manage?: boolean
	/** Narrower than `can_manage`: a listed instructor of THIS batch, or a
	 * Moderator. Only they may schedule its live classes. */
	can_schedule_classes?: boolean
	/** Moderator, Editor or Grader of THIS batch, with create on LMS Certificate. */
	can_certify?: boolean
	/** Child table rows; `course` is the LMS Course docname. */
	courses?: { course: string }[]
	zoom_account?: string
	google_meet_account?: string
	conferencing_provider?: string
}

export type BatchDetailsResource<T = BatchDetails> = {
	data: T | null
	/** True during every fetch. */
	loading: boolean
	/** The endpoint has answered at least once. */
	fetched: boolean
	error?: FrappeError
	reload: () => Promise<unknown>
}

/**
 * `get_batch_details` for a batch, shared by the page and its routed forms
 * through the SDK cache. `batchName` is a getter, so a reused page follows the
 * route param.
 */
export function useBatchDetails<T = BatchDetails>(
	batchName: () => string
): BatchDetailsResource<T> {
	const call = useFrappeQuery(batchDetailsQuery(batchName))
	const cache = useFrappeCache()
	return reactive({
		data: computed(() => (call.data.value?.message as T | undefined) ?? null),
		loading: call.isValidating,
		fetched: computed(() => call.data.value !== undefined),
		error: call.error,
		reload: () => {
			// The batch's card in the list shows its seats left too.
			cache.invalidate(['lms.lms.catalog.batches.get_batches'])
			return call.mutate()
		},
	}) as BatchDetailsResource<T>
}
