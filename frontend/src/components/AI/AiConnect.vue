<template>
	<section
		:aria-labelledby="headingId"
		:class="[
			stacked ? '' : 'rounded-6 bg-surface-gray-1 px-5 py-4',
			flash ? 'ring-2 ring-outline-gray-3' : '',
		]"
	>
		<!-- Folded, the card is one line; the button opens the form in place. -->
		<div v-if="folded" class="flex flex-wrap items-center gap-x-3 gap-y-2">
			<span
				class="lucide-sparkles size-4 shrink-0 text-ink-gray-6"
				aria-hidden="true"
			/>
			<h2 :id="headingId" class="text-base font-medium text-ink-gray-9">
				{{ heading }}
			</h2>
			<span class="min-w-0 flex-1 text-p-base text-ink-gray-6">
				{{ __('Lumi needs one key to draft and tutor.') }}
			</span>
			<Button :label="__('Connect')" @click="open" />
		</div>
		<template v-else>
			<h2
				:id="headingId"
				class="text-ink-gray-9"
				:class="stacked ? 'text-base font-semibold' : 'text-lg-semibold'"
			>
				{{ heading }}
			</h2>
			<p
				class="mt-1 text-ink-gray-6"
				:class="stacked ? 'text-p-sm' : 'text-p-base'"
			>
				{{ reason }}
			</p>
		</template>
		<form
			v-if="!folded"
			class="flex flex-col gap-3"
			:class="stacked ? 'mt-3' : 'mt-4 sm:flex-row sm:items-end'"
			@submit.prevent="submit"
		>
			<FormControl
				v-model="provider"
				type="select"
				variant="outline"
				:class="stacked ? '' : 'sm:w-48'"
				:label="__('Provider')"
				:options="providerOptions"
			/>
			<FormControl
				v-model="apiKey"
				type="password"
				variant="outline"
				class="flex-1"
				:label="__('API key')"
				:placeholder="__('Paste the key')"
				autocomplete="off"
			/>
			<Button
				type="submit"
				variant="solid"
				:class="stacked ? 'w-full' : ''"
				:label="__('Connect')"
				:loading="connecting"
				:disabled="!apiKey.trim() || !provider"
			/>
		</form>
		<p v-if="connecting && !folded" class="mt-2 text-p-sm text-ink-gray-6">
			{{ __('Checking the key and picking the models. About half a minute.') }}
		</p>
		<ErrorMessage class="mt-2" :message="error" />
	</section>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useTelemetry } from '@framework/ui/telemetry/index'
import {
	Button,
	call,
	createResource,
	ErrorMessage,
	FormControl,
} from 'frappe-ui'

type Provider = { name: string; label: string; embeds: boolean }

const props = defineProps<{
	// A chat model exists but its provider cannot embed: ask for a second key, search only.
	embeddingOnly?: boolean
	chatProvider?: string | null
	flash?: boolean
	headingId?: string
	/** Starts as one line with a Connect button, for pages where the form would crowd the rest. */
	foldable?: boolean
	/** Inside a narrow panel: no card of its own, the fields one under the other. */
	stacked?: boolean
	/** Where it shows, for product events: home or make_it_mine. */
	source?: string
}>()
const emit = defineEmits<{ connected: [] }>()

const headingId = computed(() => props.headingId || 'connect-ai')
const heading = computed(() =>
	props.embeddingOnly
		? __('One more key, for search')
		: __('Connect an AI provider')
)
const reason = computed(() => {
	if (props.embeddingOnly)
		return __(
			'{0} has no embedding model, which Lumi needs to search your material. A Gemini, OpenAI or OpenRouter key covers that part.'
		).format(chatProviderLabel.value)
	if (props.stacked) return __('Lumi needs one key to draft and tutor.')
	return __(
		'One key is enough. Lumi uses it to draft your plans, tutor your learners and search your material.'
	)
})
const opened = ref(false)
const { capture } = useTelemetry()
const open = () => {
	opened.value = true
	capture('ai_connect_opened', { source: props.source })
}
const folded = computed(() => Boolean(props.foldable) && !opened.value)
const providers = createResource({
	url: 'lms.lms.ai.api.ai_providers',
	auto: true,
}) as { data: Provider[] | null }

const providerOptions = computed(() =>
	((providers.data || []) as Provider[])
		.filter((p) => !props.embeddingOnly || p.embeds)
		.map((p) => ({ label: p.label, value: p.name }))
)
const chatProviderLabel = computed(
	() =>
		((providers.data || []) as Provider[]).find(
			(p) => p.name === props.chatProvider
		)?.label || props.chatProvider
)

const provider = ref('')
// The first listed provider is selected from the start, so the key is the only thing to fill in.
watch(
	providerOptions,
	(options) => {
		if (!options.some((o) => o.value === provider.value))
			provider.value = options[0]?.value || ''
	},
	{ immediate: true }
)
const apiKey = ref('')
const connecting = ref(false)
const error = ref('')

const submit = async () => {
	if (!provider.value && providerOptions.value.length)
		provider.value = providerOptions.value[0].value
	connecting.value = true
	error.value = ''
	try {
		const result = await call('lms.lms.ai.api.connect_ai', {
			provider: provider.value,
			api_key: apiKey.value.trim(),
			embedding_only: props.embeddingOnly ? 1 : 0,
			source: props.source,
		})
		if (!result.ok) {
			error.value = result.message
			return
		}
		apiKey.value = ''
		emit('connected')
	} catch (e: any) {
		error.value = e?.messages?.[0] || __('Something went wrong. Try again.')
	} finally {
		connecting.value = false
	}
}

defineExpose({ providerOptions })
</script>
