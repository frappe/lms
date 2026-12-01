<template>
	<template v-if="content">
		<Tooltip v-if="collapsed" :text="content.title" :side="inlineEndSide()">
			<Button
				:theme="content.theme === 'red' ? 'red' : 'gray'"
				:aria-label="content.action"
				@click="choosePlan"
			>
				<LightningIcon class="my-0.5 h-4 shrink-0" />
			</Button>
		</Tooltip>
		<SidebarCard
			v-else
			:theme="content.theme"
			:title="content.title"
			:description="content.description"
			:dismissible="false"
			:action="{
				label: content.action,
				onClick: choosePlan,
			}"
		/>
	</template>
</template>

<script setup lang="ts">
import { Button, SidebarCard, Tooltip } from 'frappe-ui'
import { LightningIcon } from 'frappe-ui/icons'
import { computed } from 'vue'
import { useTrialCard } from '@/composables/useTrialCard'
import { trialCardContent } from '@/utils/trialCard'
import { openSettings } from '@/utils'
import { inlineEndSide } from '@/utils/textDirection'
import { useTelemetry } from '@framework/ui/telemetry/index'

defineProps<{ collapsed?: boolean }>()

const { trial } = useTrialCard()
const { capture } = useTelemetry()

// same event as CRM, so upgrade clicks read the same across apps
function choosePlan() {
	capture('upgrade_plan_from_trial_banner')
	openSettings('cloud-billing')
}

const content = computed(() => trial.value && trialCardContent(trial.value))
</script>
