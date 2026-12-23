<template>
	<SettingsGroup
		v-if="manage"
		:title="__('Manage')"
		icon="lucide-sliders-horizontal"
	>
		<SettingAction
			v-if="canPublish"
			:label="published ? __('Unpublish batch') : __('Publish batch')"
			:summary="
				published
					? __(
							'Hide it from the batches list. Enrolled learners keep their access.'
					  )
					: __('List it on the batches page so learners can find it.')
			"
			:action="published ? __('Unpublish') : __('Publish')"
			:loading="manage.publishing()"
			@click="manage.togglePublish()"
		/>
		<SettingAction
			v-if="batch.data?.certification && batch.data?.can_certify"
			:label="__('Generate certificates')"
			:summary="__('Issue certificates to learners who completed the batch.')"
			:action="__('Generate')"
			@click="manage.generateCertificates()"
		/>
		<SettingAction
			v-if="batch.data?.can_delete"
			:label="__('Delete batch')"
			:summary="
				__(
					'Removes the batch with its students, courses, assessments, feedback and discussions.'
				)
			"
			:action="__('Delete')"
			danger
			@click="manage.deleteBatch()"
		/>
	</SettingsGroup>
</template>

<script setup lang="ts">
import { computed, inject } from 'vue'
import SettingAction from '@/components/InlineEdit/SettingAction.vue'
import SettingsGroup from '@/components/InlineEdit/SettingsGroup.vue'
import { injectBatchManage } from '@/pages/Batches/composables/useBatchManage'
import type { BatchDetails, SessionUser } from '@/types'
import type { BatchDetailsResource } from '@/composables/useBatchForms'

/** The final settings box: publish, certificates and delete. */
const props = defineProps<{ batch: BatchDetailsResource<BatchDetails> }>()

const manage = injectBatchManage()
const published = computed(() => Boolean(props.batch.data?.published))
// Only a Moderator publishes; the server refuses anyone else.
const user = inject<SessionUser>('$user')
const canPublish = computed(() => Boolean(user?.data?.can_publish))
</script>
