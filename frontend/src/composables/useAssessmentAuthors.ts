import { computed, toValue, type ComputedRef, type MaybeRefOrGetter } from 'vue'
import { useFrappeGetCall } from '@/data'
import type { AssessmentAuthorsInfo, AssessmentDoctype } from '@/types'

/**
 * An assessment's authors via an endpoint, since a reviewer may not read User.
 * No name, no fetch and no authors.
 */
export function useAssessmentAuthors(
	doctype: AssessmentDoctype,
	name: MaybeRefOrGetter<string | null>
): ComputedRef<AssessmentAuthorsInfo | undefined> {
	const { data } = useFrappeGetCall<{ message: AssessmentAuthorsInfo }>(
		() =>
			toValue(name) ? 'lms.lms.access.assessment.get_assessment_authors' : null,
		() => ({ doctype, name: toValue(name) }),
		undefined,
		{ keepPreviousData: false }
	)
	return computed(() => data.value?.message)
}
