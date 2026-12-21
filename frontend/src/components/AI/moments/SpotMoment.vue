<template>
	<div>
		<p class="mb-3 text-p-sm text-ink-gray-7">{{ moment.prompt }}</p>
		<!-- Chat messages from one person read as a chat thread: a bubble per message, in the
		     order they were sent, and the learner flags the ones that cross the line. -->
		<div
			v-if="isChat"
			class="overflow-hidden rounded-7 border border-outline-gray-1 bg-surface-base"
			data-testid="spot-chat"
		>
			<div
				class="flex items-center gap-2 border-b border-outline-gray-1 px-3 py-2.5"
			>
				<CharacterAvatar
					v-if="castSender"
					:who="castSender"
					:label="senderName"
					class="size-7 shrink-0"
				/>
				<span
					v-else
					class="grid size-7 shrink-0 place-items-center rounded-full bg-surface-gray-3 text-ink-gray-6"
					aria-hidden="true"
				>
					<span class="lucide-user size-4" />
				</span>
				<div class="min-w-0">
					<p class="truncate text-p-sm font-medium text-ink-gray-9">
						{{ senderName }}
					</p>
					<p v-if="moment.channel" class="truncate text-p-xs text-ink-gray-6">
						{{ moment.channel }}
					</p>
				</div>
			</div>
			<div class="flex flex-col items-start gap-1 p-3">
				<template v-for="(segment, i) in moment.segments" :key="i">
					<!-- When the chat picks up again, as a real chat shows the time. -->
					<p
						v-if="segment.time"
						class="w-full py-1 text-center text-p-xs text-ink-gray-6"
						:class="{ 'mt-2': i > 0 }"
						data-testid="spot-time"
					>
						{{ segment.time }}
					</p>
					<!-- The learner's own message, or another person's reply: on the other side,
					     read but never tapped. -->
					<div
						v-if="otherSide(i)"
						class="max-w-[min(88%,28rem)] self-end"
						data-testid="spot-reply"
					>
						<p
							v-if="otherSide(i) !== otherSide(i - 1) || segment.time"
							class="mb-0.5 text-end text-p-xs text-ink-gray-6"
						>
							{{ otherSide(i) }}
						</p>
						<p
							class="rounded-[16px_4px_4px_16px] border border-outline-gray-2 bg-surface-base px-3 py-2 text-p-sm text-ink-gray-8"
						>
							{{ segment.text }}
						</p>
					</div>
					<button
						v-else
						type="button"
						data-moment-option
						:disabled="!!result"
						:aria-pressed="picked.has(i)"
						class="flex max-w-[min(88%,28rem)] items-start gap-2 rounded-[4px_16px_16px_4px] border px-3 py-2 text-start text-p-sm transition-colors"
						:class="bubbleClass(i)"
						@click="toggle(i)"
					>
						<span>{{ segment.text }}</span>
						<span
							v-if="bubbleIcon(i)"
							class="mt-0.5 size-3.5 shrink-0"
							:class="bubbleIcon(i)"
							aria-hidden="true"
						/>
					</button>
				</template>
			</div>
		</div>
		<!-- One row per part of the scene, two columns when there is room, so a long
		     scene fits without scrolling. -->
		<div v-else class="grid grid-cols-1 gap-2 sm:grid-cols-2">
			<button
				v-for="(segment, i) in moment.segments"
				:key="i"
				type="button"
				data-moment-option
				:disabled="!!result"
				:aria-pressed="picked.has(i)"
				class="flex items-start gap-2 rounded-5 border px-3 py-2 text-start text-p-sm text-ink-gray-9 transition-colors"
				:class="segmentClass(i)"
				@click="toggle(i)"
			>
				<span
					class="mt-0.5 size-4 shrink-0"
					:class="segmentIcon(i)"
					aria-hidden="true"
				/>
				<span>{{ segment.text }}</span>
			</button>
		</div>
		<div v-if="!result" class="mt-3 flex items-center justify-between">
			<span class="text-p-xs text-ink-gray-6">{{
				active && tappable.length <= 9
					? __('Tap to mark, or press 1 to {0}. Enter checks.', [
							tappable.length,
					  ])
					: __('Tap to mark, tap again to undo.')
			}}</span>
			<Button
				variant="solid"
				size="sm"
				:disabled="!picked.size"
				@click="check"
				>{{ __('Check') }}</Button
			>
		</div>
		<p v-else class="mt-3 text-p-sm text-ink-gray-7">
			{{
				result.correct
					? __('You spotted them all.')
					: spottedAny
					? __('Green ones you got right. Your tutor will ask about the rest.')
					: __('None of these was the issue. Your tutor will ask about it.')
			}}
		</p>
	</div>
</template>

<script setup lang="ts">
import { computed, ref, toRef } from 'vue'
import { useMomentKeys } from '@/composables/useMomentKeys'
import { Button } from 'frappe-ui'
import CharacterAvatar from '@/components/AI/CharacterAvatar.vue'
import { CAST_NAMES, isCastKey } from '@/utils/characters'

const props = defineProps<{
	moment: Record<string, any>
	result?: Record<string, any> | null
	active?: boolean
}>()
const emit = defineEmits<{ answer: [result: Record<string, unknown>] }>()

const picked = ref(new Set<number>(props.result?.picked || []))

// Chat messages show as a thread, whoever sent them: a cast member, or someone outside the cast
// such as "A colleague". A scene, an email or a document keeps the grid.
const castSender = isCastKey(props.moment.cast) ? props.moment.cast : null
const namedSender =
	typeof props.moment.sender === 'string' ? props.moment.sender.trim() : ''
const senderName = castSender ? CAST_NAMES[castSender] : namedSender
const isChat = Boolean(senderName)

// In a chat thread the learner's own messages, and any other person's replies, give the exchange
// its sense. They are read, not tapped, so the number keys count only what the sender wrote.
// Named here by who sent them: "You", or the cast member replying.
const otherSide = (i: number): string => {
	const segment = props.moment.segments[i]
	if (!isChat || !segment) return ''
	if (segment.from_you) return __('You')
	const who = segment.reply_from
	return isCastKey(who) && who !== castSender ? CAST_NAMES[who] : ''
}
const tappable = computed<number[]>(() =>
	(props.moment.segments as unknown[])
		.map((_, i) => i)
		.filter((i) => !otherSide(i))
)

const toggle = (i: number) => {
	const next = new Set(picked.value)
	if (next.has(i)) next.delete(i)
	else next.add(i)
	picked.value = next
}

const check = () => {
	const segments = props.moment.segments as {
		text: string
		is_issue: boolean
	}[]
	const missed = segments
		.filter((s, i) => s.is_issue && !picked.value.has(i))
		.map((s) => s.text)
	const wrong = segments
		.filter((s, i) => !s.is_issue && picked.value.has(i))
		.map((s) => s.text)
	emit('answer', {
		correct: !missed.length && !wrong.length,
		picked: [...picked.value],
		summary: { missed, marked_but_fine: wrong },
	})
}

const spottedAny = computed(() =>
	props.moment.segments.some(
		(segment: { is_issue?: boolean }, i: number) =>
			segment.is_issue && picked.value.has(i)
	)
)

const segmentClass = (i: number) => {
	const segment = props.moment.segments[i]
	if (!props.result)
		return picked.value.has(i)
			? 'border-outline-amber-2 bg-surface-amber-2 text-ink-gray-9'
			: 'border-outline-gray-2 bg-surface-base hover:border-outline-gray-4'
	if (segment.is_issue && picked.value.has(i))
		return 'border-outline-green-2 bg-surface-green-2 text-ink-gray-9'
	if (picked.value.has(i))
		return 'border-outline-red-2 bg-surface-red-2 text-ink-gray-9 line-through'
	return 'border-outline-gray-1 bg-surface-base text-ink-gray-6'
}

// A flagged bubble is a dark outline, as a picked chip is in the sort exercise. After the check
// only the learner's own flags take a colour: a missed one stays as it was, for the tutor to ask.
const bubbleClass = (i: number) => {
	const segment = props.moment.segments[i]
	if (!props.result)
		return picked.value.has(i)
			? 'border-[var(--ink-gray-8)] bg-surface-base text-ink-gray-9 shadow-[inset_0_0_0_1px_var(--ink-gray-8)]'
			: 'border-transparent bg-surface-gray-2 text-ink-gray-9 hover:border-outline-gray-3'
	if (segment.is_issue && picked.value.has(i))
		return 'border-outline-green-2 bg-surface-green-2 text-ink-gray-9'
	if (picked.value.has(i))
		return 'border-outline-red-2 bg-surface-red-2 text-ink-gray-9 line-through'
	return 'border-transparent bg-surface-gray-2 text-ink-gray-6'
}

const bubbleIcon = (i: number) => {
	if (!picked.value.has(i)) return ''
	if (!props.result) return 'lucide-flag text-ink-gray-8'
	return props.moment.segments[i].is_issue
		? 'lucide-flag text-ink-green-7'
		: 'lucide-circle-x text-ink-red-6'
}

const segmentIcon = (i: number) => {
	const segment = props.moment.segments[i]
	if (!props.result)
		return picked.value.has(i)
			? 'lucide-square-check text-ink-amber-7'
			: 'lucide-square text-ink-gray-6'
	if (segment.is_issue && picked.value.has(i))
		return 'lucide-circle-alert text-ink-green-7'
	if (picked.value.has(i)) return 'lucide-circle-x text-ink-red-6'
	return 'lucide-circle text-ink-gray-4'
}

useMomentKeys(
	toRef(props, 'active'),
	() => (props.result ? 0 : tappable.value.length),
	(n) => toggle(tappable.value[n]),
	() => {
		if (!props.result && picked.value.size) check()
	}
)
</script>
