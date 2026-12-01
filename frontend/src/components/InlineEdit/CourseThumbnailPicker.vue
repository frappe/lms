<template>
	<div class="flex flex-col gap-4 py-3 @lg:flex-row @lg:items-center @lg:gap-5">
		<div class="relative w-full max-w-xs shrink-0 @lg:w-48">
			<CourseThumbnail
				class="grid aspect-video w-full place-items-center rounded-4"
				:image="image"
				:color="tint"
				:icon="icon"
				data-testid="thumbnail-preview"
			/>
			<Tooltip
				v-if="image"
				:text="
					__(
						'Without an image, or if it does not load, the card shows the colour and icon.'
					)
				"
			>
				<span
					class="lucide-info absolute end-2 top-2 size-4 text-ink-gray-5"
					:aria-label="__('How the thumbnail falls back')"
					data-testid="thumbnail-info"
					role="img"
					tabindex="0"
				/>
			</Tooltip>
		</div>

		<div class="flex min-w-0 flex-1 flex-col gap-2">
			<div ref="colourRow" class="flex items-center gap-2">
				<div
					class="flex min-w-0 flex-1 items-center gap-1"
					role="group"
					:aria-label="__('Thumbnail colour')"
				>
					<ThumbnailSwatch
						v-for="color in quickColours"
						:key="color"
						:color="color"
						:picked="isPicked(color)"
						@pick="pickColour"
					/>
					<Popover v-if="moreColours.length" align="start">
						<template #trigger>
							<Button
								variant="ghost"
								:label="`+${moreColours.length}`"
								icon-right="lucide-chevron-down"
								:aria-label="__('More colours')"
							/>
						</template>
						<template #default>
							<div
								class="grid grid-cols-4 gap-1 p-2"
								role="group"
								:aria-label="__('More colours')"
							>
								<ThumbnailSwatch
									v-for="color in moreColours"
									:key="color"
									:color="color"
									:picked="isPicked(color)"
									@pick="pickColour"
								/>
							</div>
						</template>
					</Popover>
				</div>
				<div ref="actions" class="flex shrink-0 items-center gap-2">
					<Tooltip :text="__('Shuffle')">
						<Button
							icon="lucide-shuffle"
							:aria-label="__('Shuffle')"
							@click="shuffle"
						/>
					</Tooltip>
					<Tooltip :text="image ? __('Replace image') : __('Upload image')">
						<Button
							icon="lucide-image-plus"
							:loading="uploading"
							:aria-label="image ? __('Replace image') : __('Upload image')"
							data-testid="upload-image"
							@click="input?.click()"
						/>
					</Tooltip>
					<Tooltip v-if="image" :text="__('Remove image')">
						<Button
							icon="lucide-trash-2"
							:aria-label="__('Remove image')"
							@click="image = ''"
						/>
					</Tooltip>
					<input
						ref="input"
						type="file"
						:accept="IMAGE_ACCEPT"
						class="hidden"
						@change="onPick"
					/>
				</div>
			</div>

			<div ref="row" class="flex min-w-0 items-center gap-1">
				<div
					class="flex min-w-0 flex-1 items-center gap-1 overflow-hidden"
					role="group"
					:aria-label="__('Thumbnail icon')"
				>
					<button
						v-for="name in quickIcons"
						:key="name"
						type="button"
						class="flex size-11 shrink-0 items-center justify-center rounded-4 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
						:class="
							isIcon(name)
								? courseTint(tint)
								: 'text-ink-gray-7 hover:bg-surface-gray-2 hover:text-ink-gray-9'
						"
						:aria-label="name.replace(/-/g, ' ')"
						:aria-pressed="isIcon(name)"
						@click="icon = name"
					>
						<span class="size-5" :class="courseIcon(name)" aria-hidden="true" />
					</button>
				</div>
				<div ref="allIcons" class="shrink-0">
					<Popover align="end">
						<template #trigger>
							<Button
								variant="ghost"
								:label="__('All icons')"
								icon-right="lucide-chevron-down"
							/>
						</template>
						<template #default>
							<div class="w-[22rem] max-w-[calc(100vw-2rem)] p-3">
								<CourseIconPicker v-model="icon" :tint="tint" />
							</div>
						</template>
					</Popover>
				</div>
			</div>
		</div>
	</div>
</template>

<script setup lang="ts">
import { computed, useTemplateRef } from 'vue'
import { Button, Popover, Tooltip } from 'frappe-ui'
import { useElementSize } from '@vueuse/core'
import CourseIconPicker from '@/components/InlineEdit/CourseIconPicker.vue'
import CourseThumbnail from '@/components/Courses/CourseThumbnail.vue'
import ThumbnailSwatch from '@/components/InlineEdit/ThumbnailSwatch.vue'
import { IMAGE_ACCEPT, useImageUpload } from '@/composables/useImageUpload'
import {
	COURSE_ICONS,
	courseColor,
	courseIcon,
	shuffleThumbnail,
	hasCourseIcon,
} from '@/utils/courseIcons'
import { COURSE_SWATCHES, courseTint } from '@/utils/courseTints'

/** The course card thumbnail: a colour and icon, or an uploaded image. */
const image = defineModel<string | null | undefined>('image')
const tint = defineModel<string | null | undefined>('tint')
const icon = defineModel<string | null | undefined>('icon')

const input = useTemplateRef<HTMLInputElement>('input')
const { uploading, onPick } = useImageUpload(image)

const CELL = 44
const GAP = 4

const { width: rowWidth } = useElementSize(useTemplateRef<HTMLElement>('row'))
const { width: allWidth } = useElementSize(
	useTemplateRef<HTMLElement>('allIcons')
)

// Empty while the course shows its colour alone.
const picked = computed(() => (hasCourseIcon(icon.value) ? icon.value! : ''))

/** As many curated icons as fit one row beside All icons, the picked one always among them. */
const quickIcons = computed<string[]>(() => {
	const fit = Math.floor((rowWidth.value - allWidth.value) / (CELL + GAP))
	const count = Math.max(fit, 1)
	const first = COURSE_ICONS.slice(0, count)
	if (!picked.value || first.includes(picked.value)) return first
	return [picked.value, ...first.slice(0, count - 1)]
})

const isIcon = (name: string): boolean => picked.value === name

const isPicked = (color: string): boolean =>
	(tint.value || '').toLowerCase() === color

const COLOURS = Object.keys(COURSE_SWATCHES)
const SWATCH = 36
const MORE = 68

const { width: colourRowWidth } = useElementSize(
	useTemplateRef<HTMLElement>('colourRow')
)
const { width: actionsWidth } = useElementSize(
	useTemplateRef<HTMLElement>('actions')
)

/** As many colours as fit beside the actions; the rest go in a +N menu, the picked one always shown. */
const quickColours = computed<string[]>(() => {
	const room = colourRowWidth.value - actionsWidth.value - 8 + 4
	if (!colourRowWidth.value || room >= COLOURS.length * SWATCH) return COLOURS
	const count = Math.max(Math.floor((room - MORE) / SWATCH), 1)
	const first = COLOURS.slice(0, count)
	const current = COLOURS.find(isPicked)
	if (!current || first.includes(current)) return first
	return [current, ...first.slice(0, count - 1)]
})

const moreColours = computed<string[]>(() =>
	COLOURS.filter((color) => !quickColours.value.includes(color))
)

function pickColour(color: string): void {
	tint.value = courseColor(color)
}

function shuffle(): void {
	const next = shuffleThumbnail(tint.value, icon.value)
	tint.value = next.color
	icon.value = next.icon
}
</script>
