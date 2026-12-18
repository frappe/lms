<template>
	<SettingsLayout :title="__('Lesson embeds')">
		<template #header-actions>
			<Button
				data-testid="new-embed"
				variant="solid"
				icon-left="lucide-plus"
				:label="__('New embed')"
				:disabled="saving"
				@click="openDialog()"
			/>
		</template>

		<ErrorMessage v-if="resource.error" :message="resource.error as Error" />
		<div v-else-if="resource.data" class="flex flex-col gap-8">
			<section>
				<h2 class="mb-3 text-p-base-medium text-ink-gray-8">
					{{ __('Trusted embeds') }}
				</h2>
				<div v-if="resource.data.trusted.length" class="grid grid-cols-2 gap-3">
					<EmbedCard
						v-for="(embed, index) in resource.data.trusted"
						:key="embed.name || embed.url_pattern"
						:data-testid="`embed-card-trusted-${index}`"
						icon="lucide-frame"
						:title="embed.title"
						:pattern="embed.url_pattern"
						:enabled="embed.enabled"
						:lessons="embed.lessons"
						configurable
						:disabled="saving"
						@toggle="(value) => toggle(embed, value)"
						@configure="openDialog(index)"
					/>
				</div>
				<p v-else class="text-p-sm text-ink-gray-6">
					{{ __('Add a site you trust to embed it in lessons.') }}
				</p>
			</section>

			<section
				v-for="group in builtinGroups"
				:key="group.category"
				:data-testid="`embed-group-${group.category}`"
			>
				<h2 class="mb-3 text-p-base-medium text-ink-gray-8">
					{{ group.label }}
				</h2>
				<div class="grid grid-cols-2 gap-3">
					<EmbedCard
						v-for="{ provider, rows, enabled, lessons } in group.cards"
						:key="provider.key"
						:data-testid="`embed-card-${provider.key}`"
						:icon="provider.icon"
						:title="__(provider.label)"
						:enabled="enabled"
						:lessons="lessons"
						:disabled="saving"
						@toggle="(value) => toggleBuiltin(rows, value)"
					/>
				</div>
			</section>
		</div>
		<div v-else data-testid="embeds-loading" class="flex justify-center py-8">
			<LoadingIndicator class="size-5 text-ink-gray-5" />
		</div>

		<TrustedEmbedDialog
			v-model:open="dialogOpen"
			:embed="
				editingIndex === undefined ? null : resource.data?.trusted[editingIndex]
			"
			:save="(embed) => saveTrusted(embed, editingIndex)"
			:remove="() => deleteTrusted(editingIndex!)"
		/>
	</SettingsLayout>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { Button, ErrorMessage, LoadingIndicator } from 'frappe-ui'
import SettingsLayout from '@/components/Layouts/settings/desktop/SettingsLayout.vue'
import EmbedCard from '@/components/Settings/LessonEmbeds/EmbedCard.vue'
import TrustedEmbedDialog from '@/components/Settings/LessonEmbeds/TrustedEmbedDialog.vue'
import { useLessonEmbeds } from '@/components/Settings/LessonEmbeds/lessonEmbeds'
import { BUILTIN_PROVIDERS } from '@/utils/embeds/providers'

const { resource, saving, toggle, toggleBuiltin, saveTrusted, deleteTrusted } =
	useLessonEmbeds()

const dialogOpen = ref(false)
const editingIndex = ref<number>()

const openDialog = (index?: number) => {
	editingIndex.value = index
	dialogOpen.value = true
}

const findBuiltin = (key: string) =>
	resource.data?.builtin.find((row) => row.key === key)

// One card per switch: a provider plus the keys that share its switch.
const switchRows = (key: string) =>
	[
		key,
		...BUILTIN_PROVIDERS.filter(
			(provider) => provider.sharesSwitchWith === key
		).map((provider) => provider.key),
	].flatMap((rowKey) => findBuiltin(rowKey) ?? [])

const builtinGroups = computed(() =>
	(
		[
			['Video', __('Video')],
			['Documents', __('Documents')],
			['Code', __('Code')],
		] as const
	).map(([category, label]) => ({
		category,
		label,
		cards: BUILTIN_PROVIDERS.filter(
			(provider) => provider.category === category && !provider.sharesSwitchWith
		).flatMap((provider) => {
			const rows = switchRows(provider.key)
			if (!rows.length) return []
			const lessons = rows.reduce((total, row) => total + row.lessons, 0)
			return [{ provider, rows, enabled: rows[0].enabled, lessons }]
		}),
	}))
)
</script>
