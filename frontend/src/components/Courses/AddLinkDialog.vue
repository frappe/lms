<template>
	<FormShell :title="__('Add a link')" size="lg" @close="emit('close')">
		<template #default>
			<form class="flex flex-col gap-2" @submit.prevent="submit">
				<FormControl
					v-model="url"
					type="url"
					variant="outline"
					:label="__('Link')"
					placeholder="https://intranet.example.com/policies/posh"
					autofocus
				/>
				<p class="text-p-sm text-ink-gray-6">
					{{
						__(
							'A page that opens without logging in. Lumi reads just that one page.'
						)
					}}
				</p>
				<ErrorMessage :message="addUrl.error" />
			</form>
		</template>
		<template #actions>
			<HeaderButton
				:label="__('Add')"
				variant="solid"
				:disabled="!url.trim()"
				:loading="addUrl.loading"
				@click="submit"
			/>
		</template>
	</FormShell>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { createResource, ErrorMessage, FormControl } from 'frappe-ui'
import FormShell from '@/components/FormShell.vue'
import HeaderButton from '@/components/HeaderButton.vue'

const props = defineProps<{
	/** The course, made on the first thing that needs it. */
	ensureCourse: () => Promise<string>
}>()
const emit = defineEmits<{ close: []; added: [sources: unknown[]] }>()

const url = ref('')

const addUrl = createResource({
	url: 'lms.lms.ai.api.add_url',
	onSuccess: (sources: unknown[]) => {
		emit('added', sources)
		emit('close')
	},
})

const submit = () => {
	if (url.value.trim())
		props
			.ensureCourse()
			.then((course) => addUrl.submit({ course, url: url.value.trim() }))
}
</script>
