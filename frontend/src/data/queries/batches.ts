import { toValue, type MaybeRefOrGetter } from 'vue'
import { frappeQuery } from '@/data/sdk'

const DETAILS_METHOD = 'lms.lms.batches.details.get_batch_details'

/** The batch page's batch, shared with its routed forms. */
export function batchDetailsQuery(batch: MaybeRefOrGetter<string>) {
	const params = () => ({ batch: toValue(batch) })
	return frappeQuery({
		method: DETAILS_METHOD,
		params,
		key: () => [DETAILS_METHOD, params()],
	})
}
