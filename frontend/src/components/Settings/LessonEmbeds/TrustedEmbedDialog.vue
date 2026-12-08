<template>
	<Dialog
		v-model:open="open"
		:title="embed ? __('Edit embed') : __('New embed')"
		size="md"
	>
		<form class="flex flex-col gap-4" @submit.prevent="submit">
			<FormControl
				v-model="title"
				data-testid="embed-title"
				type="text"
				:label="__('Name')"
				required
			/>
			<FormControl
				v-model="pattern"
				data-testid="embed-pattern"
				type="text"
				:label="__('URL pattern')"
				placeholder="https://view.genial.ly/*"
				:description="__('Use * to match any part of the path')"
				required
			/>
			<ErrorMessage :message="error" />
			<div class="flex items-center gap-2">
				<Button
					v-if="embed"
					data-testid="embed-delete"
					theme="red"
					:label="__('Delete')"
					:loading="busy === 'delete'"
					:disabled="Boolean(busy)"
					@click="run('delete', remove)"
				/>
				<Button
					data-testid="embed-save"
					type="submit"
					variant="solid"
					class="ms-auto"
					:label="__('Save')"
					:loading="busy === 'save'"
					:disabled="!canSave"
				/>
			</div>
		</form>
	</Dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Button, Dialog, ErrorMessage, FormControl } from 'frappe-ui'
import type { TrustedEmbed } from '@/components/Settings/LessonEmbeds/lessonEmbeds'
import { cleanError } from '@/utils'

const props = defineProps<{
	embed?: TrustedEmbed | null
	save: (embed: TrustedEmbed) => Promise<unknown>
	remove: () => Promise<unknown>
}>()

const open = defineModel<boolean>('open', { default: false })

const title = ref('')
const pattern = ref('')
const error = ref('')
const busy = ref<'save' | 'delete' | null>(null)

watch(open, (isOpen) => {
	if (!isOpen) return
	title.value = props.embed?.title ?? ''
	pattern.value = props.embed?.url_pattern ?? ''
	error.value = ''
})

const canSave = computed(
	() => Boolean(title.value.trim() && pattern.value.trim()) && !busy.value
)

const submit = () =>
	run('save', () =>
		props.save({
			...(props.embed?.name ? { name: props.embed.name } : {}),
			title: title.value.trim(),
			url_pattern: pattern.value.trim(),
			enabled: props.embed?.enabled ?? true,
		})
	)

/** Closes on success; a rejected write stays open with the server's message. */
async function run(action: 'save' | 'delete', write: () => Promise<unknown>) {
	if (busy.value) return
	busy.value = action
	error.value = ''
	try {
		await write()
		open.value = false
	} catch (err: any) {
		error.value =
			cleanError(err?.messages?.[0]) || __('Could not save this embed')
	} finally {
		busy.value = null
	}
}
</script>
