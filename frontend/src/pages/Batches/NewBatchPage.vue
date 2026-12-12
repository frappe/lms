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
import DraftPage from '@/components/InlineEdit/DraftPage.vue'
import BatchOverview from '@/pages/Batches/BatchOverview.vue'
import { useBatchDraft } from '@/pages/Batches/composables/useBatchDraft'
import { useSettings } from '@/stores/settings'
import type { BatchDetails, SessionUser } from '@/types'
import type { BatchDetailsResource } from '@/composables/useBatchForms'

const user = inject<SessionUser>('$user')!

const canCreate = computed<boolean>(() => {
	if ((window as Window & { read_only_mode?: boolean }).read_only_mode) {
		return false
	}
	return Boolean(user.data?.is_moderator || user.data?.is_instructor)
})

const form = useBatchDraft(
	undefined,
	useSettings().settings.data?.primary_currency
)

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
}) as unknown as BatchDetailsResource<BatchDetails>
</script>
