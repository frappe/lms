<template>
	<div class="rounded-7 border border-outline-gray-2 p-5">
		<div class="flex items-center gap-3">
			<CharacterAvatar v-if="avatar" :who="avatar" class="size-9 shrink-0" />
			<span
				v-else
				class="flex size-9 shrink-0 items-center justify-center rounded-full bg-surface-gray-2"
			>
				<span :class="icon" class="size-4 text-ink-gray-7" aria-hidden="true" />
			</span>
			<div class="min-w-0">
				<div class="text-p-base font-medium text-ink-gray-9">{{ label }}</div>
				<div class="text-p-sm text-ink-gray-6">
					{{ __('Change it from the Overview tab') }}
				</div>
			</div>
		</div>
		<ol
			v-if="kind === 'lumi' && points.length"
			class="mt-4 space-y-1.5 text-p-base text-ink-gray-8"
		>
			<li v-for="(point, i) in points" :key="i" class="flex gap-3">
				<span class="w-4 shrink-0 tabular-nums text-ink-gray-6">{{
					i + 1
				}}</span>
				<span>{{ point.heading }}</span>
			</li>
		</ol>
		<p
			v-else-if="kind === 'roleplay' && data.learner_task"
			class="mt-4 text-p-base text-ink-gray-8"
		>
			{{ data.learner_task }}
		</p>
		<p
			v-else-if="kind === 'scenario' && data.situation"
			class="mt-4 text-p-base text-ink-gray-8"
		>
			{{ data.situation }}
		</p>
	</div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import CharacterAvatar from '@/components/AI/CharacterAvatar.vue'
import { CAST_NAMES, TUTOR_NAME, isCastKey } from '@/utils/characters'
import type { CharacterKey } from '@/utils/characters'
import type { AIBlockKind } from '@/utils/aiLessonBlock'

const props = defineProps<{ kind: AIBlockKind; data: Record<string, any> }>()

const points = computed<{ heading: string }[]>(() => props.data.points || [])

const avatar = computed<CharacterKey | null>(() => {
	if (props.kind === 'lumi') return 'lumi'
	if (props.kind === 'roleplay' && isCastKey(props.data.cast))
		return props.data.cast
	return null
})

const icon = computed(
	() =>
		({
			roleplay: 'lucide-messages-square',
			scenario: 'lucide-signpost',
			finish: 'lucide-flag',
			lumi: 'lucide-sparkles',
		}[props.kind])
)

const label = computed(() => {
	if (props.kind === 'lumi')
		return __('Lesson with {0} · {1} key ideas').format(
			TUTOR_NAME,
			points.value.length
		)
	if (props.kind === 'roleplay') {
		const name = isCastKey(props.data.cast)
			? CAST_NAMES[props.data.cast]
			: props.data.character
		return name ? __('Role-play with {0}').format(name) : __('Role-play')
	}
	if (props.kind === 'scenario') return __('Scenario')
	return __('Finish: how it went')
})
</script>
