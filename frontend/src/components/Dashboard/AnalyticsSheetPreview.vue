<template>
	<div class="flex min-h-0 flex-1 flex-col bg-surface-base">
		<div
			class="flex h-10 shrink-0 items-center gap-3 border-b border-outline-gray-1 px-3 text-xs"
			aria-hidden="true"
		>
			<span
				class="min-w-11 rounded-4 bg-surface-gray-2 px-2 py-1 text-center tabular-nums text-ink-gray-7"
				dir="ltr"
			>
				{{ reference }}
			</span>
			<span class="truncate text-ink-gray-8">{{ selectedValue }}</span>
		</div>
		<div
			ref="scroller"
			class="max-h-[60vh] min-h-0 flex-1 overflow-auto overscroll-contain md:max-h-none"
		>
			<table
				role="grid"
				tabindex="0"
				class="border-separate border-spacing-0 text-xs text-ink-gray-8 outline-none"
				:aria-label="__('Preview of the {0} sheet').format(sheet.name)"
				:aria-activedescendant="cellId(selected.row, selected.column)"
				@keydown="move"
			>
				<thead>
					<tr>
						<th :class="[HEADING, 'start-0 z-20 w-10 min-w-10']">
							<span class="sr-only">{{ __('Row') }}</span>
						</th>
						<th
							v-for="column in columns"
							:key="column"
							scope="col"
							:class="HEADING"
						>
							{{ letter(column - 1) }}
						</th>
					</tr>
				</thead>
				<tbody>
					<tr v-for="(row, rowIndex) in sheet.rows" :key="rowIndex">
						<th
							scope="row"
							class="sticky start-0 z-10 h-7 border-b border-e border-outline-gray-1 bg-surface-gray-1 px-1.5 text-center font-normal tabular-nums text-ink-gray-6"
						>
							{{ rowIndex + 1 }}
						</th>
						<td
							v-for="column in columns"
							:id="cellId(rowIndex, column - 1)"
							:key="column"
							role="gridcell"
							class="h-7 max-w-64 cursor-default scroll-ms-10 scroll-mt-7 truncate border-b border-e border-outline-gray-1 px-2"
							:class="{
								'bg-surface-gray-1 font-semibold': rowIndex === 0,
								'text-end tabular-nums': typeof row[column - 1] === 'number',
								'ring-2 ring-inset ring-outline-blue-6': isSelected(
									rowIndex,
									column - 1
								),
							}"
							:aria-selected="isSelected(rowIndex, column - 1)"
							:title="String(row[column - 1] ?? '')"
							@click="select(rowIndex, column - 1)"
						>
							{{ row[column - 1] }}
						</td>
					</tr>
				</tbody>
			</table>
		</div>
		<div
			class="flex min-h-12 shrink-0 flex-wrap items-center justify-between gap-x-4 gap-y-1 border-t border-outline-gray-1 bg-surface-gray-1 px-3 py-2"
		>
			<TabButtons
				v-model="active"
				:options="tabs"
				:aria-label="__('Sheets')"
				@update:model-value="select(1, 0)"
			/>
			<p
				v-if="hiddenRows && sheet === studentSheet"
				class="text-p-xs text-ink-gray-6"
			>
				{{
					__('Showing {0} of {1} rows, the file has them all').format(
						shown.toLocaleString(),
						(shown + hiddenRows).toLocaleString()
					)
				}}
			</p>
		</div>
	</div>
</template>

<script setup lang="ts">
import { computed, nextTick, reactive, ref, useId, useTemplateRef } from 'vue'
import { TabButtons } from 'frappe-ui'
import type { AnalyticsPreviewSheet } from '@/types'

const props = defineProps<{
	sheets: AnalyticsPreviewSheet[]
	/** Students the preview leaves out. */
	hiddenRows: number
}>()

const HEADING =
	'sticky top-0 z-10 h-7 border-b border-e border-outline-gray-1 bg-surface-gray-1 px-2 text-center font-normal text-ink-gray-6'
// The server sends the summary first, then the students.
const STUDENTS = 1

const gridId = useId()
const scroller = useTemplateRef<HTMLElement>('scroller')
const active = ref<number>(STUDENTS)
const selected = reactive({ row: 1, column: 0 })

const tabs = computed(() =>
	props.sheets.map(({ name }, value) => ({ label: name, value }))
)
const studentSheet = computed(() => props.sheets[STUDENTS])
const shown = computed<number>(() => studentSheet.value.rows.length - 1)
// A new preview can hold fewer sheets than the one it replaces.
const sheet = computed<AnalyticsPreviewSheet>(
	() => props.sheets[active.value] ?? studentSheet.value
)
const columns = computed<number>(() =>
	Math.max(...sheet.value.rows.map((row) => row.length))
)

const reference = computed<string>(
	() => `${letter(selected.column)}${selected.row + 1}`
)
const selectedValue = computed(
	() => sheet.value.rows[selected.row]?.[selected.column] ?? ''
)

const letter = (column: number): string => String.fromCharCode(65 + column)
const cellId = (row: number, column: number): string =>
	`${gridId}-${row}-${column}`
const isSelected = (row: number, column: number): boolean =>
	selected.row === row && selected.column === column

function select(row: number, column: number): void {
	selected.row = Math.max(0, Math.min(row, sheet.value.rows.length - 1))
	selected.column = Math.max(0, Math.min(column, columns.value - 1))
}

function move(event: KeyboardEvent): void {
	const forward = getComputedStyle(scroller.value!).direction === 'rtl' ? -1 : 1
	const step = {
		ArrowUp: [-1, 0],
		ArrowDown: [1, 0],
		ArrowLeft: [0, -forward],
		ArrowRight: [0, forward],
	}[event.key]
	if (!step) return
	event.preventDefault()
	select(selected.row + step[0], selected.column + step[1])
	nextTick(() =>
		document
			.getElementById(cellId(selected.row, selected.column))
			?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
	)
}
</script>
