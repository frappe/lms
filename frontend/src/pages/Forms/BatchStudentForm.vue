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
import { useRoute } from 'vue-router'
import EnrollStudentsForm from '@/components/Enrollment/EnrollStudentsForm.vue'
import { paidKindForBatch } from '@/components/Enrollment/enrollment'
import {
	batchRouteLocation,
	useBatchDetails,
} from '@/composables/useBatchForms'
import { useFormRoute } from '@/composables/useFormRoute'
import { useCan, useFrappeCache } from '@/data'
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

// A UX gate: validate_owner() on LMS Batch Enrollment lets only the batch's
// editors enroll others, not its Graders or Live class conductors.
const mayEnroll = useCan('LMS Batch Enrollment', 'create')
const refusal = computed(() => {
	if (readOnlyMode) return __('This site is in read-only mode.')
	if (mayEnroll.data.value === false) {
		return __('You do not have permission to enroll students.')
	}
	if (!batch.data?.can_change_instructors) {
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

const cache = useFrappeCache()

// The batch details (seats left), the student list and the counts behind this form.
const reloadDashboard = () => {
	cache.invalidate(['lms.lms.dashboard.batch.get_batch_students'])
	cache.invalidate(['lms.lms.dashboard.batch.get_batch_dashboard_stats'])
	batch.reload()
}

const onEnrolled = () => {
	reloadDashboard()
}
</script>
