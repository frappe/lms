<template>
	<!-- z-[1]: above the page, below any open dialog, as the other corner panels. -->
	<aside
		:aria-label="__('Help')"
		class="fixed bottom-5 end-5 top-[62px] z-[1] flex w-80 flex-col gap-2 rounded-6 bg-surface-elevation-2 p-3 text-ink-gray-9 shadow-2xl"
	>
		<div class="flex items-center justify-between px-2 py-1.5">
			<div class="text-base font-medium">{{ __('Help') }}</div>
			<div class="flex gap-1">
				<Button
					variant="ghost"
					:aria-label="__('Open the docs')"
					@click="openExternal(DOCS_LINK)"
				>
					<template #icon>
						<span class="lucide-arrow-up-right size-4" aria-hidden="true" />
					</template>
				</Button>
				<Button variant="ghost" :aria-label="__('Close')" @click="close">
					<template #icon>
						<span class="lucide-x size-4" aria-hidden="true" />
					</template>
				</Button>
			</div>
		</div>
		<TextInput
			ref="searchInput"
			v-model="search"
			class="mx-1"
			:placeholder="__('Search articles')"
		>
			<template #prefix>
				<span class="lucide-search size-4 text-ink-gray-5" aria-hidden="true" />
			</template>
		</TextInput>
		<div class="flex flex-col gap-1 overflow-y-auto">
			<div v-for="article in shown" :key="article.title" class="flex flex-col">
				<button
					type="button"
					class="flex items-center gap-2 rounded-4 p-1.5 text-start text-base text-ink-gray-8 hover:bg-surface-gray-1"
					:aria-expanded="isOpen(article)"
					@click="toggle(article)"
				>
					<span
						:class="
							isOpen(article) ? 'lucide-chevron-down' : 'lucide-chevron-right'
						"
						class="size-4 shrink-0 text-ink-gray-5"
						aria-hidden="true"
					/>
					{{ article.title }}
				</button>
				<div v-show="isOpen(article)" class="ms-5 flex flex-col gap-1">
					<button
						v-for="page in article.subArticles"
						:key="page.name"
						type="button"
						class="group flex items-center justify-between gap-2 rounded-4 p-1.5 text-start text-base text-ink-gray-8 hover:bg-surface-gray-1"
						@click="openExternal(`${DOCS_LINK}/${page.name}`)"
					>
						<span class="flex items-center gap-2">
							<span
								class="lucide-file-text size-4 shrink-0 text-ink-gray-5"
								aria-hidden="true"
							/>
							{{ page.title }}
						</span>
						<span
							class="lucide-arrow-up-right hidden size-4 text-ink-gray-5 group-hover:block"
							aria-hidden="true"
						/>
					</button>
				</div>
			</div>
		</div>
	</aside>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { Button, TextInput } from 'frappe-ui'
import { openExternal } from '@/utils/openExternal'
import {
	DOCS_LINK,
	HELP_ARTICLES,
	helpOpen,
	type HelpArticle,
} from '@/utils/help'

/** Learning's help articles, opened from Help in the sidebar. Each links to its page in the docs. */
const search = ref('')
const opened = ref(new Set<string>())
const searchInput = ref<{ el?: HTMLInputElement } | null>(null)

const matches = (text: string) =>
	text.toLowerCase().includes(search.value.trim().toLowerCase())

// A search shows the groups that match, opened, with only the pages that match.
const shown = computed<HelpArticle[]>(() => {
	if (!search.value.trim()) return HELP_ARTICLES
	return HELP_ARTICLES.map((article) => ({
		...article,
		subArticles: matches(article.title)
			? article.subArticles
			: article.subArticles.filter((page) => matches(page.title)),
	})).filter((article) => article.subArticles.length)
})

const isOpen = (article: HelpArticle) =>
	Boolean(search.value.trim()) || opened.value.has(article.title)

function toggle(article: HelpArticle) {
	const next = new Set(opened.value)
	if (next.has(article.title)) next.delete(article.title)
	else next.add(article.title)
	opened.value = next
}

function close() {
	helpOpen.value = false
}

onMounted(() => searchInput.value?.el?.focus())
</script>
