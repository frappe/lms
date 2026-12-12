<template>
	<EnrollStudentsForm
		:target="target"
		:refusal="refusal"
		:loading="loadingBatch"
		:failed="!batch.data && Boolean(batch.error)"
		@retry="batch.reload().catch(() => {})"
		@close="close"
		@enrolled="onEnrolled"
	/>
</template>

<script setup lang="ts">
import { computed, inject } from 'vue'
import { getCachedResource } from 'frappe-ui'
import { useRoute } from 'vue-router'
import EnrollStudentsForm from '@/components/Enrollment/EnrollStudentsForm.vue'
import { paidKindForBatch } from '@/components/Enrollment/enrollment'
import {
	batchRouteLocation,
	useBatchDetails,
} from '@/composables/useBatchForms'
import { useFormRoute } from '@/composables/useFormRoute'
import { useSWRConfig } from '@/data'
import type { EnrollTarget, SessionUser } from '@/types'

const props = defineProps<{
	batchName: string
}>()

const user = inject<SessionUser>('$user')!
const route = useRoute()
const readOnlyMode = (window as Window & { read_only_mode?: boolean })
	.read_only_mode
const batch = useBatchDetails(() => props.batchName)

const { close } = useFormRoute(
	batchRouteLocation('BatchDetail', props.batchName, route.hash)
)

const loadingBatch = computed(() => !batch.data && batch.loading)

// Copied from BatchDetail.vue's isAdmin() gate on the Enroll button. A URL does
// not go through a button. Read-only was not on that button, but every other
// converted form checks it and a read-only site cannot insert.
//
// UX gate, not an authorization boundary — validate_owner() on LMS Batch
// Enrollment is, and it now also passes a tagged LMS Instructor via can_author_batch.
const refusal = computed(() => {
	if (readOnlyMode) return __('This site is in read-only mode.')
	if (!user.data?.is_moderator && !batch.data?.can_manage) {
		return __('You do not have permission to enroll students in this batch.')
	}
	return ''
})

const target = computed<EnrollTarget | null>(() => {
	if (!batch.data) return null
	return {
		doctype: 'LMS Batch',
		name: props.batchName,
		paidKind: paidKindForBatch(batch.data),
		priceLabel: batch.data.price ?? null,
	}
})

const { mutate } = useSWRConfig()

// The batch details (seats left), the student list and the counts behind this form.
const reloadDashboard = () => {
	// shortcut: the list is still a frappe-ui resource in useDashboardStudents;
	// revalidate it by SDK key once that composable moves.
	getCachedResource(['batchDashboardStudents', props.batchName])?.reload()
	mutate((key) =>
		key.startsWith('lms.lms.dashboard.batch.get_batch_dashboard_stats?')
	)
	batch.reload()
}

const onEnrolled = () => {
	reloadDashboard()
}
</script>
