<template>
	<DraftPage
		kind="batch"
		:form="form"
		:doc="form.doc.value"
		:canCreate="canCreate"
	>
		<BatchOverview :batch="batch" />
	</DraftPage>
</template>

<script setup lang="ts">
import { computed, inject, reactive } from 'vue'
import { useOnboarding } from '@framework/ui/components/Onboarding/index'
import DraftPage from '@/components/InlineEdit/DraftPage.vue'
import BatchOverview from '@/pages/Batches/BatchOverview.vue'
import { useBatchDraft } from '@/pages/Batches/composables/useBatchDraft'
import { useSettings } from '@/stores/settings'
import { seesOnboarding } from '@/utils/onboarding'
import type { BatchDetails, Resource, SessionUser } from '@/types'

const user = inject<SessionUser>('$user')!
const { updateOnboardingStep } = useOnboarding('learning')

const canCreate = computed<boolean>(() => {
	if ((window as Window & { read_only_mode?: boolean }).read_only_mode) {
		return false
	}
	return Boolean(
		user.data?.is_moderator ||
			user.data?.is_instructor ||
			user.data?.is_evaluator
	)
})

const form = useBatchDraft(() => {
	if (seesOnboarding(user.data)) updateOnboardingStep('create_first_batch')
}, useSettings().settings.data?.primary_currency)

const batch = reactive({
	data: computed(
		() =>
			({
				...form.doc.value,
				name: '',
				title: form.doc.value?.title?.trim() || '',
				instructors: [],
				student_count: 0,
				can_change_instructors: true,
			} as unknown as BatchDetails)
	),
}) as unknown as Resource<BatchDetails>
</script>
