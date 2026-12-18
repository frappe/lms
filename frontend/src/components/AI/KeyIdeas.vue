<template>
	<!-- The lesson's notes, for the learner to read at any point: each idea opens on what Lumi
	     teaches about it, and the material it comes from. -->
	<div ref="list">
		<ol :aria-label="__('Key ideas')">
			<li
				v-for="idea in ideas"
				:key="idea.idea"
				class="border-b border-outline-gray-1 last:border-b-0"
			>
				<button
					type="button"
					class="-mx-2.5 flex w-[calc(100%+1.25rem)] items-center gap-2.5 rounded-5 px-2.5 py-2 text-start hover:bg-surface-gray-1"
					:aria-expanded="open.has(idea.idea)"
					@click="toggle(idea.idea)"
				>
					<span
						class="size-4 shrink-0"
						:class="
							idea.confirmed
								? 'lucide-circle-check text-ink-green-6'
								: 'lucide-circle text-ink-gray-5'
						"
						aria-hidden="true"
					/>
					<span
						class="min-w-0 flex-1 text-p-base"
						:class="
							idea.confirmed ? 'font-medium text-ink-gray-9' : 'text-ink-gray-7'
						"
					>
						{{ idea.heading }}
						<span class="sr-only">{{
							idea.confirmed ? __('covered') : __('not covered yet')
						}}</span>
					</span>
					<span
						v-if="idea.body"
						class="lucide-chevron-down size-4 shrink-0 text-ink-gray-6 transition-transform"
						:class="{ 'rotate-180': open.has(idea.idea) }"
						aria-hidden="true"
					/>
				</button>
				<div v-if="idea.body && open.has(idea.idea)" class="pb-3 ps-[1.625rem]">
					<p class="whitespace-pre-line text-p-base text-ink-gray-8">
						{{ idea.body }}
					</p>
					<p
						v-if="sourcesOf(idea).length"
						class="mt-2 flex flex-wrap items-center gap-x-1.5 text-p-sm text-ink-gray-6"
					>
						<span class="lucide-file-text size-3.5" aria-hidden="true" />
						{{ __('From') }}
						<template v-for="(source, i) in sourcesOf(idea)" :key="source.href">
							<span v-if="i">{{ __('and') }}</span>
							<a
								:href="safeUrl(source.href)"
								v-external
								class="text-ink-gray-7 underline decoration-[var(--outline-gray-3)] underline-offset-4 hover:text-ink-gray-9"
							>
								{{ source.label }}
							</a>
						</template>
					</p>
				</div>
			</li>
		</ol>
		<CitationPreview :container="list" />
	</div>
</template>

<script setup lang="ts">
import { inject, ref } from 'vue'
import CitationPreview from '@/components/AI/CitationPreview.vue'
import { safeUrl } from '@/utils/safeUrl'

export interface KeyIdea {
	idea: number
	heading: string
	confirmed: boolean
	taught: boolean
	body?: string
	source?: string
}

defineProps<{ ideas: KeyIdea[] }>()

const list = ref<HTMLElement | null>(null)

const open = ref(new Set<number>())
const toggle = (idea: number) => {
	const next = new Set(open.value)
	if (!next.delete(idea)) next.add(idea)
	open.value = next
}

// The lesson block links a source to the course's document, the same way Lumi's citations are.
const sourceLink = inject<((source: string) => string | null) | null>(
	'sourceLink',
	null
)

/** "Policy · p.3" reads as "Policy, page 3". */
const labelOf = (source: string): string => {
	const page = source.match(/^(.+?) · p\.(\d+)(?:[-–]\d+)?$/)
	return page ? __('{0}, page {1}').format(page[1], page[2]) : source
}

/** "Policy · p.3, Guide" as links: only material the course still has, each once. */
const sourcesOf = (idea: KeyIdea): { label: string; href: string }[] => {
	if (!sourceLink || !idea.source) return []
	const found = new Map<string, string>()
	for (const part of idea.source.split(',')) {
		const href = sourceLink(part.trim())
		if (!href || found.has(href)) continue
		found.set(href, labelOf(part.trim()))
	}
	return [...found].map(([href, label]) => ({ href, label }))
}
</script>
