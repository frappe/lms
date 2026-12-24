<template>
	<!-- A lesson with Lumi or a role-play fills the page, so moving between lessons
	     sits up here instead of under it. -->
	<div v-if="lessonTotal" class="flex items-center gap-2">
		<Tooltip :text="prevTooltip">
			<span class="inline-flex" tabindex="-1">
				<Button variant="subtle" :disabled="!hasPrev" @click="emit('prev')">
					<template #prefix>
						<span
							class="lucide-chevron-left size-4 rtl:rotate-180"
							aria-hidden="true"
						/>
					</template>
					{{ __('Previous') }}
				</Button>
			</span>
		</Tooltip>
		<Button
			v-if="outlineReady && !hasNext"
			variant="subtle"
			:route="courseRoute"
			data-testid="header-back-to-course"
		>
			{{ __('Back to course') }}
		</Button>
		<Tooltip v-else :text="nextTooltip">
			<span class="inline-flex" tabindex="-1">
				<Button
					variant="subtle"
					:aria-label="
						isNextLocked
							? __('Complete this lesson to move to the next')
							: undefined
					"
					:disabled="!canGoNext || !hasNext"
					@click="emit('next')"
				>
					{{ __('Next') }}
					<template #suffix>
						<span
							v-if="isNextLocked"
							class="lucide-lock size-4"
							aria-hidden="true"
						/>
						<span
							v-else
							class="lucide-chevron-right size-4 rtl:rotate-180"
							aria-hidden="true"
						/>
					</template>
				</Button>
			</span>
		</Tooltip>
	</div>
	<Button v-if="canZen" @click="emit('zen')">
		<template #prefix>
			<span class="lucide-maximize-2 size-4" aria-hidden="true" />
		</template>
		{{ __('Zen mode') }}
	</Button>
	<!-- On a narrow screen the chapters open as a sheet, so no floating button sits
	     over the chat's message box. -->
	<Button v-if="showChaptersButton" variant="subtle" @click="emit('chapters')">
		<template #prefix>
			<span class="lucide-panel-right-open size-4" />
		</template>
		{{ __('Chapters') }}
	</Button>
</template>
<script setup lang="ts">
import { Button, Tooltip } from 'frappe-ui'
import type { RouteLocationRaw } from 'vue-router'

defineProps<{
	lessonTotal: number
	hasPrev: boolean
	hasNext: boolean
	canGoNext: boolean
	isNextLocked: boolean
	outlineReady: boolean
	prevTooltip: string
	nextTooltip: string
	courseRoute: RouteLocationRaw
	canZen: boolean
	showChaptersButton: boolean
}>()
const emit = defineEmits<{
	(e: 'prev' | 'next' | 'zen' | 'chapters'): void
}>()
</script>
