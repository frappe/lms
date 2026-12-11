<template>
	<div class="relative flex min-h-0 flex-1 flex-col">
		<div
			class="max-h-[60vh] min-h-0 flex-1 overflow-auto overscroll-contain px-6 pb-20 pt-6 [scrollbar-gutter:stable] md:max-h-none"
			tabindex="0"
			role="group"
			:aria-label="__('Preview of the export')"
		>
			<div ref="bounds" class="w-full">
				<div
					v-if="height"
					dir="ltr"
					class="mx-auto overflow-hidden rounded shadow-sm"
					:style="{
						width: `${page.width * scale}px`,
						height: `${height * scale}px`,
					}"
				>
					<iframe
						sandbox=""
						class="origin-top-left border-0"
						:title="__('Preview of the report')"
						:srcdoc="reportDocument(html, page)"
						:style="{
							width: `${page.width}px`,
							height: `${height}px`,
							transform: `scale(${scale})`,
						}"
					/>
				</div>
			</div>
		</div>
		<div
			v-if="height"
			class="absolute inset-x-0 bottom-4 mx-auto flex w-fit items-center gap-1 rounded-6 bg-surface-elevation-2 p-1 text-sm text-ink-gray-8 shadow-lg ring-1 ring-outline-gray-1"
			role="group"
			:aria-label="__('Zoom')"
		>
			<Button
				variant="ghost"
				icon="lucide-minus"
				:label="__('Zoom out')"
				:disabled="scale <= MIN_ZOOM"
				@click="zoomBy(-ZOOM_STEP)"
			/>
			<span class="w-11 text-center tabular-nums" aria-live="polite">
				{{ Math.round(scale * 100) }}%
			</span>
			<Button
				variant="ghost"
				icon="lucide-plus"
				:label="__('Zoom in')"
				:disabled="scale >= MAX_ZOOM"
				@click="zoomBy(ZOOM_STEP)"
			/>
			<span
				class="mx-1 h-4 border-s border-outline-gray-2"
				aria-hidden="true"
			/>
			<Button
				variant="ghost"
				:label="__('Fit width')"
				:disabled="zoom === null"
				@click="zoom = null"
			/>
		</div>
	</div>
</template>

<script setup lang="ts">
import { computed, ref, useTemplateRef, watch } from 'vue'
import { Button } from 'frappe-ui'
import { useElementSize } from '@vueuse/core'
import { measureReport, reportDocument } from '@/utils/dashboard/export'
import type { ReportPage } from '@/utils/dashboard/export'

const props = defineProps<{
	html: string
	page: ReportPage
}>()

const ZOOM_STEP = 0.1
const MIN_ZOOM = 0.3
const MAX_ZOOM = 2

const { width: available } = useElementSize(useTemplateRef('bounds'))
const height = ref<number>(0)
// Null fits the page to the pane.
const zoom = ref<number | null>(null)
const scale = computed<number>(
	() => zoom.value ?? Math.min(1, available.value / props.page.width)
)

function zoomBy(step: number): void {
	const next = Math.round((scale.value + step) * 10) / 10
	zoom.value = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, next))
}

// The frame that shows the report has no same origin, so it cannot be asked how
// tall the report came out; a throwaway one that can be asked measures it first.
watch(
	() => [props.html, props.page] as const,
	async ([html, page], _previous, onCleanup) => {
		let stale = false
		onCleanup(() => (stale = true))
		const measured = await measureReport(html, page)
		if (!stale) height.value = measured.height
	},
	{ immediate: true }
)
</script>
