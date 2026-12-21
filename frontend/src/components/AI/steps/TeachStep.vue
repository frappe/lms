<template>
	<div class="flex min-h-0 flex-1 flex-col">
		<div
			class="flex flex-wrap items-center gap-3 border-b border-outline-gray-1 px-4 py-3 sm:px-6"
		>
			<span class="relative shrink-0">
				<CharacterAvatar who="lumi" class="size-8" />
				<span
					class="absolute -bottom-0.5 -end-0.5 size-2.5 rounded-full border-2 border-outline-base bg-surface-green-5"
					aria-hidden="true"
				/>
			</span>
			<div class="min-w-0 flex-1">
				<div
					v-if="title"
					class="truncate text-p-base font-semibold text-ink-gray-9"
				>
					{{ title }}
				</div>
				<div class="truncate text-p-xs text-ink-gray-6">
					{{ __('Lesson with {0}', [TUTOR_NAME]) }}
					<template v-if="stepLabel">· {{ stepLabel }}</template>
				</div>
			</div>
			<!-- Key ideas stay one glance away: a small progress strip that opens the
			     lesson's notes over the chat, so reading them never moves the conversation. -->
			<Popover
				v-if="ideas.length && !isMobile"
				v-model:open="showIdeas"
				side="bottom"
				align="end"
				:autoFocus="false"
				@open="focusIdeas"
			>
				<template #trigger>
					<button type="button" :class="stripClass" :aria-expanded="showIdeas">
						<ProgressTiles v-bind="tiles" />
						<span :class="chevronClass" aria-hidden="true" />
					</button>
				</template>
				<template #default>
					<!-- Focus lands on the panel, not its first idea, so a click shows no ring there
					     and Tab still goes straight into the list. -->
					<div
						ref="ideasPanel"
						tabindex="-1"
						:aria-label="__('Key ideas')"
						class="flex max-h-[min(560px,calc(100dvh-10rem))] w-[420px] outline-none max-w-[calc(100vw-2rem)] flex-col"
						data-testid="key-ideas-popover"
					>
						<div
							class="flex items-center justify-between gap-3 px-4 pb-2 pt-3.5"
						>
							<div class="text-base font-semibold text-ink-gray-9">
								{{ __('Key ideas') }}
							</div>
							<div class="text-p-xs text-ink-gray-6">{{ coveredLabel }}</div>
						</div>
						<KeyIdeas :ideas="ideas" class="overflow-y-auto px-4 pb-2" />
					</div>
				</template>
			</Popover>
			<button
				v-else-if="ideas.length"
				type="button"
				:class="stripClass"
				:aria-expanded="showIdeas"
				@click="showIdeas = !showIdeas"
			>
				<ProgressTiles v-bind="tiles" />
				<span :class="chevronClass" aria-hidden="true" />
			</button>
			<!-- What Lumi keeps, one tap away beside the key ideas, so a learner can know it before
			     they share anything. -->
			<InfoTip
				:label="__('What {0} remembers').format(TUTOR_NAME)"
				:text="
					__(
						'{0} remembers what you tell her until seven days after your last lesson.'
					).format(TUTOR_NAME)
				"
			/>
			<!-- Only on a conversation opened again: on a new one, Start was a moment ago. -->
			<!-- An icon alone on a phone, where the lesson's title needs the room. -->
			<Button
				v-if="resumed && session"
				variant="ghost"
				:loading="starting"
				:aria-label="__('Start over')"
				:title="__('Start over')"
				data-testid="start-over"
				@click="startOver"
			>
				<span class="flex items-center gap-1.5">
					<span class="lucide-rotate-ccw size-4" aria-hidden="true" />
					<span class="hidden sm:inline">{{ __('Start over') }}</span>
				</span>
			</Button>
			<slot name="actions" />
		</div>
		<!-- On a phone the notes come up from the bottom, with the room to read them. -->
		<BottomSheet
			v-if="isMobile"
			v-model="showIdeas"
			:ariaLabel="__('Key ideas')"
			data-testid="key-ideas-sheet"
		>
			<template #header>
				<div>
					<div class="text-p-lg-semibold text-ink-gray-9">
						{{ __('Key ideas') }}
					</div>
					<div class="mt-0.5 text-p-xs text-ink-gray-6">{{ coveredLabel }}</div>
				</div>
			</template>
			<KeyIdeas :ideas="ideas" class="px-3" />
		</BottomSheet>
		<div v-if="!session" class="flex-1 overflow-y-auto">
			<div
				class="mx-auto flex w-full max-w-[820px] flex-col items-center px-4 py-10 text-center sm:px-6 sm:py-16"
			>
				<CharacterAvatar who="lumi" mood="happy" class="size-24 sm:size-28" />
				<h2 class="mt-4 text-lg-semibold text-ink-gray-9">
					{{
						ready
							? __("You've finished this lesson")
							: __("Hi, I'm {0}").format(TUTOR_NAME)
					}}
				</h2>
				<p
					v-if="ready"
					class="mt-2 max-w-md text-balance text-p-base text-ink-gray-7"
				>
					{{
						__(
							'Move on to the next step whenever you like, or go through it with {0} again.'
						).format(TUTOR_NAME)
					}}
				</p>
				<!-- One sentence a line, so neither breaks unevenly. -->
				<p v-else class="mt-2 text-p-base text-ink-gray-7">
					<span class="block">{{
						__("I'll be your tutor for this session.")
					}}</span>
					<span class="block">{{
						__('Nothing here is graded, so think out loud.')
					}}</span>
				</p>
				<!-- Side by side: the next step leads, and going through it again is the second choice. -->
				<div
					v-if="ready"
					class="mt-6 flex flex-wrap items-center justify-center gap-2"
				>
					<Button
						variant="solid"
						:label="__('Next step')"
						@click="emit('next')"
					/>
					<Button
						variant="subtle"
						:loading="starting"
						:label="__('Go through it again')"
						data-testid="take-again"
						@click="start"
					/>
				</div>
				<template v-if="showModePicker && !ready">
					<p class="mt-6 text-p-sm text-ink-gray-7">
						{{ __('How would you like to talk?') }}
					</p>
					<div
						class="mt-2 grid w-full max-w-sm grid-cols-2 gap-2"
						role="radiogroup"
						:aria-label="__('How would you like to talk?')"
					>
						<button
							v-for="option in modes"
							:key="option.value"
							type="button"
							role="radio"
							:aria-checked="mode === option.value"
							class="flex flex-col items-center gap-1.5 rounded-7 border p-3 text-p-sm transition-colors"
							:class="
								mode === option.value
									? 'border-outline-gray-5 bg-surface-gray-1 text-ink-gray-9'
									: 'border-outline-gray-2 text-ink-gray-7 hover:border-outline-gray-3'
							"
							@click="mode = option.value"
						>
							<span class="size-5" :class="option.icon" />
							{{ option.label }}
						</button>
					</div>
					<p class="mt-2 text-p-xs text-ink-gray-6">
						{{ __('You can switch any time while you talk.') }}
					</p>
				</template>
				<Button
					v-if="!ready"
					class="mt-6"
					variant="solid"
					:loading="starting"
					@click="start"
				>
					<template #prefix><span class="lucide-sparkles size-4" /></template>
					{{ __('Start learning with {0}').format(TUTOR_NAME) }}
				</Button>
			</div>
		</div>
		<template v-else>
			<FlowChat
				:session="session"
				:assistant-name="TUTOR_NAME"
				character="lumi"
				:placeholder="__('Reply to {0}').format(TUTOR_NAME)"
				:tool-labels="toolLabels()"
				hide-first-message
				voice
				one-question
				run-method="lms.lms.ai.api.lesson_reply"
				:message-actions="['simpler', 'replay', 'source']"
				:commands="commands"
				:waiting-text="__('{0} is typing', [TUTOR_NAME])"
				:done="ready && allConfirmed"
				@messages="refreshSoon"
				@moment="recordMoment"
			>
				<template #done>
					<div class="-mx-2 flex gap-3 px-2 py-2">
						<CharacterAvatar
							who="lumi"
							mood="happy"
							:label="TUTOR_NAME"
							class="size-8 shrink-0"
						/>
						<div class="min-w-0 flex-1">
							<div class="text-p-sm font-semibold text-ink-gray-9">
								{{ TUTOR_NAME }}
							</div>
							<div
								class="mt-1.5 flex flex-col gap-3 rounded-7 border border-outline-green-2 bg-surface-green-1 px-4 py-3"
							>
								<div class="text-p-sm text-ink-gray-8">
									<span class="text-base-medium text-ink-gray-9">{{
										__("You're ready to practise.")
									}}</span>
									{{ __('Next, try it out in a real situation.') }}
								</div>
								<Button
									variant="solid"
									class="self-start"
									:label="__('Start practising')"
									@click="emit('next')"
								/>
							</div>
						</div>
					</div>
				</template>
			</FlowChat>
		</template>
	</div>
</template>

<script setup lang="ts">
import { lessonApi } from '@/utils/lessonApi'
import { computed, inject, nextTick, onBeforeUnmount, ref } from 'vue'
import { Button, Popover, toast } from 'frappe-ui'
import type { Socket } from 'socket.io-client'
import FlowChat from '@/components/AI/FlowChat.vue'
import InfoTip from '@/components/InfoTip.vue'
import CharacterAvatar from '@/components/AI/CharacterAvatar.vue'
import KeyIdeas, { type KeyIdea } from '@/components/AI/KeyIdeas.vue'
import ProgressTiles from '@/components/AI/ProgressTiles.vue'
import BottomSheet from '@/components/BottomSheet.vue'
import { useScreenSize } from '@/utils/composables'
import { useOpening } from '@/composables/useOpening'
import {
	preferredMode,
	rememberMode,
	useVoice,
	type VoiceMode,
} from '@/composables/useVoice'
import { TUTOR_NAME } from '@/utils/characters'
import { toolLabels } from '@/utils/lessonChat'
import { createDialog } from '@/utils/dialogs'
import { resourceErrorMessage } from '@/utils/resource'

const props = withDefaults(
	defineProps<{
		activity: Record<string, any>
		lesson: string
		ideas?: KeyIdea[]
		/** The lesson's title, and "Lesson 1 of 5", for the header strip. */
		title?: string
		stepLabel?: string
	}>(),
	{ ideas: () => [], title: '', stepLabel: '' }
)
const emit = defineEmits<{ next: []; refresh: [] }>()
const socket = inject<Socket>('$socket')

const { canListen } = useVoice()
// Typing is the first choice and the one a learner starts on; Speak stays a tap away.
const savedMode = preferredMode()
const mode = ref<VoiceMode>(savedMode || 'type')
// A learner who chose before starts in that mode and switches from the chat.
const showModePicker = canListen && !savedMode
const modes = [
	{ value: 'type' as const, label: __('Type'), icon: 'lucide-keyboard' },
	{ value: 'speak' as const, label: __('Speak'), icon: 'lucide-mic' },
]

const starting = ref(false)
const showIdeas = ref(false)
const { isMobile } = useScreenSize()
const ideasPanel = ref<HTMLElement | null>(null)
const focusIdeas = () => nextTick(() => ideasPanel.value?.focus())
const stripClass =
	'flex items-center gap-2 rounded-4 border border-outline-gray-2 px-2.5 py-1.5 text-p-xs text-ink-gray-8 hover:bg-surface-gray-1'
const chevronClass = computed(() => [
	'size-3.5',
	showIdeas.value ? 'lucide-chevron-up' : 'lucide-chevron-down',
])
const tiles = computed(() => ({
	done: confirmed.value,
	total: props.ideas.length,
	label: __('{0} of {1} key ideas').format(confirmed.value, props.ideas.length),
}))
const coveredLabel = computed(() =>
	__('{0} of {1} covered').format(confirmed.value, props.ideas.length)
)
// A lesson left unfinished a short while ago opens where it was: the server keeps the
// conversation and each confirmed key idea, so a page loaded again by mistake loses nothing.
// That holds for a finished lesson being gone through again, too. Any other lesson opens on
// its start screen.
const ready = computed(() => props.activity.evidence?.status === 'Graded')
const session = ref<string | null>(props.activity.resume || null)
// Gone through again, a finished lesson stays finished; its run ends with its last key idea.
const allConfirmed = computed(() => props.ideas.every((idea) => idea.confirmed))
const resumed = ref(Boolean(session.value))
const confirmed = computed(
	() => props.ideas.filter((idea) => idea.confirmed).length
)

// Lumi writes her opening while the learner reads this screen. A finished lesson is rarely
// taken again, so it waits for the click.
const opening = useOpening(
	() => props.lesson,
	() => 'lumi',
	() => canListen && mode.value === 'speak'
)
if (!ready.value && !session.value) opening.prepare()

const commands = [
	{
		name: 'explain',
		label: __('Explain it another way'),
		message: __('Can you explain that another way?'),
	},
	{
		name: 'hint',
		label: __('Give me a hint'),
		message: __('Can I have a hint?'),
	},
	{
		name: 'example',
		label: __('Show a real example'),
		message: __('Can you show me a real example?'),
	},
	{
		name: 'skip',
		label: __('I know this, move on'),
		message: __('I already know this one. Can we move on?'),
	},
]

const start = async () => {
	if (canListen) rememberMode(mode.value)
	starting.value = true
	try {
		await opening.ready()
		session.value = await lessonApi.startTeaching(
			props.lesson,
			canListen ? mode.value : 'unavailable'
		)
		resumed.value = false
		emit('refresh')
	} catch (err) {
		toast.error(resourceErrorMessage(err))
	} finally {
		starting.value = false
	}
}

// Starting over opens a new conversation and unticks the key ideas, so it is asked for twice.
const startOver = () =>
	createDialog({
		title: __('Start this lesson over?'),
		message: __(
			'{0} starts again from the beginning, and the key ideas you have covered are cleared.'
		).format(TUTOR_NAME),
		actions: [
			{
				label: __('Start over'),
				variant: 'solid',
				onClick: async ({ close }: { close: () => void }) => {
					close()
					await start()
				},
			},
		],
	})

// A missed moment counts against its idea, so the final check can come back to it.
const recordMoment = (payload: Record<string, unknown>) => {
	// A reply has no verdict yet; the tutor's confirm_idea call is what counts it.
	if (payload.correct === null) return
	lessonApi
		.recordMoment(props.lesson, {
			idea: (payload.idea as number | null) ?? null,
			correct: Boolean(payload.correct),
		})
		.catch(() => null)
}

// The chat reports every streamed word. The page only needs the state once a reply has
// settled, such as the lesson being finished, so it waits for a pause. Ticked ideas arrive
// on their own through the socket below.
let settle: ReturnType<typeof setTimeout> | null = null
const refreshSoon = () => {
	if (settle) clearTimeout(settle)
	settle = setTimeout(() => emit('refresh'), 1500)
}
onBeforeUnmount(() => settle && clearTimeout(settle))

const onIdeas = (data: { lesson: string }) => {
	if (data?.lesson === props.lesson) emit('refresh')
}
socket?.on('lms_lesson_ideas', onIdeas)
onBeforeUnmount(() => socket?.off('lms_lesson_ideas', onIdeas))
</script>
