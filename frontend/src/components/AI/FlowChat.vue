<template>
	<div class="flex min-h-0 flex-1 flex-col">
		<VoiceStage
			v-if="mode === 'speak'"
			:character="character || 'lumi'"
			:assistant-name="assistantName"
			:caption="speech.caption.value || (voiceIdle ? lastLine : '')"
			:speaking="speech.speaking.value"
			:running="running"
			:thinking-label="toolLabel"
			:moment="stageMoment"
			:result="stageMoment ? results[stageMoment.id] : undefined"
			@answer="answerMoment"
		>
			<!-- What comes after the last reply, such as the way on to practice, belongs on
			     the stage too, not only in the transcript. -->
			<template v-if="done && !running" #after>
				<slot name="done" />
			</template>
		</VoiceStage>
		<div v-else ref="scroller" class="flex-1 overflow-y-auto">
			<div class="flex w-full flex-col gap-1 px-4 py-5 sm:px-6">
				<slot name="before" />
				<div v-if="loading && !messages.length" class="space-y-3">
					<div class="h-4 w-2/3 animate-pulse rounded-4 bg-surface-gray-2" />
					<div class="h-4 w-1/2 animate-pulse rounded-4 bg-surface-gray-2" />
				</div>
				<div
					v-else-if="!messages.length && !partial && !running && emptyText"
					class="-mx-2 flex gap-3 px-2 py-2"
				>
					<CharacterAvatar
						v-if="character"
						:who="character"
						mood="happy"
						:label="assistantName"
						class="size-8 shrink-0"
					/>
					<Avatar v-else :label="assistantName" size="lg" class="shrink-0" />
					<div class="min-w-0 flex-1">
						<div class="text-p-sm font-semibold text-ink-gray-9">
							{{ assistantName }}
						</div>
						<p class="mt-0.5 text-p-base text-ink-gray-8">{{ emptyText }}</p>
					</div>
				</div>
				<div
					v-for="message in messages"
					:key="message.key"
					class="group relative -mx-2 flex gap-3 rounded-6 px-2 py-2 transition-colors hover:bg-surface-gray-1"
				>
					<template v-if="message.role === 'assistant'">
						<CharacterAvatar
							v-if="character"
							:who="character"
							:mood="message.moments.length ? 'curious' : 'calm'"
							:label="assistantName"
							class="size-8 shrink-0"
						/>
						<Avatar v-else :label="assistantName" size="lg" class="shrink-0" />
					</template>
					<Avatar
						v-else
						:label="userName"
						:image="userImage"
						size="lg"
						class="shrink-0"
					/>
					<div class="flex min-w-0 flex-1 flex-col gap-2.5">
						<div class="min-w-0">
							<div class="flex items-baseline gap-2">
								<span class="text-p-sm font-semibold text-ink-gray-9">{{
									message.role === 'assistant' ? assistantName : __('You')
								}}</span>
								<time
									v-if="message.ts"
									class="text-p-xs text-ink-gray-6"
									:datetime="dayjs.unix(message.ts).toISOString()"
									>{{ dayjs.unix(message.ts).format('LT') }}</time
								>
							</div>
							<!-- A long reply arrives as short messages, one per paragraph, like a chat. -->
							<div
								v-if="message.text && message.role === 'assistant'"
								class="flex flex-col gap-3"
							>
								<div
									v-for="(part, p) in paragraphs(message.text)"
									:key="p"
									class="prose prose-sm max-w-none text-p-base text-ink-gray-8 prose-p:my-1 prose-ul:my-1"
									v-safe-html:rich="render(part)"
								/>
							</div>
							<p
								v-else-if="message.text"
								class="mt-0.5 whitespace-pre-wrap text-p-base text-ink-gray-8"
							>
								{{ message.text }}
							</p>
						</div>
						<MomentBlock
							v-for="item in message.moments"
							:key="momentKey(item)"
							:id="item.id"
							:moment="item.moment"
							:result="results[item.id]"
							:active="item.id === currentMoment?.id"
							class="max-w-[720px]"
							@answer="answerMoment"
						/>
					</div>
					<div
						v-if="
							message.role === 'assistant' &&
							message.text &&
							(canSimplify(message) ||
								(voice && messageActions.includes('replay')) ||
								(messageActions.includes('source') && sourceOf(message)))
						"
						role="toolbar"
						:aria-label="__('Message actions')"
						class="absolute -top-3.5 end-3 flex gap-0.5 rounded-4 border border-outline-gray-2 bg-surface-base p-0.5 opacity-0 shadow-sm transition-opacity focus-within:opacity-100 group-hover:opacity-100"
					>
						<Button
							v-if="canSimplify(message)"
							variant="ghost"
							size="sm"
							:label="__('Say it simpler')"
							:disabled="running || disabled"
							@click="saySimpler"
						/>
						<Button
							v-if="voice && messageActions.includes('replay')"
							variant="ghost"
							size="sm"
							icon="lucide-volume-2"
							:aria-label="__('Replay voice')"
							@click="replay(message)"
						/>
						<Button
							v-if="messageActions.includes('source') && sourceOf(message)"
							variant="ghost"
							size="sm"
							icon="lucide-book-open"
							:aria-label="__('Show source')"
							:href="safeUrl(sourceOf(message))"
						/>
					</div>
				</div>
				<div v-if="running && partial" class="-mx-2 flex gap-3 px-2 py-2">
					<CharacterAvatar
						v-if="character"
						:who="character"
						mood="think"
						:label="assistantName"
						class="size-8 shrink-0"
					/>
					<Avatar v-else :label="assistantName" size="lg" class="shrink-0" />
					<div class="min-w-0 flex-1">
						<div class="text-p-sm font-semibold text-ink-gray-9">
							{{ assistantName }}
						</div>
						<div class="flex flex-col gap-3">
							<div
								v-for="(part, p) in paragraphs(partial)"
								:key="p"
								class="prose prose-sm max-w-none text-p-base text-ink-gray-8 prose-p:my-1"
								v-safe-html:rich="render(part)"
							/>
						</div>
					</div>
				</div>
				<ErrorMessage v-if="error" :message="error" />
				<slot v-if="done && !running" name="done" />
			</div>
		</div>
		<CitationPreview :container="scroller" />
		<div v-if="!readOnly" class="w-full px-4 pb-4 sm:px-6 sm:pb-5">
			<div
				v-if="((running && !partial) || holdingNext) && mode !== 'speak'"
				class="flex items-center gap-2 px-1 pb-2 text-p-xs text-ink-gray-6"
				role="status"
			>
				<span class="flex gap-1" aria-hidden="true">
					<span
						class="size-1.5 animate-bounce rounded-full bg-surface-gray-6"
					/>
					<span
						class="size-1.5 animate-bounce rounded-full bg-surface-gray-5 [animation-delay:150ms]"
					/>
					<span
						class="size-1.5 animate-bounce rounded-full bg-surface-gray-4 [animation-delay:300ms]"
					/>
				</span>
				{{ waitingLabel }}
			</div>
			<p
				v-if="queued && mode !== 'speak'"
				class="truncate px-1 pb-2 text-p-xs text-ink-gray-6"
				role="status"
			>
				{{ __('Sends when {0} finishes: {1}').format(assistantName, queued) }}
			</p>
			<!-- An exercise is answered by tapping, so the mic and its controls step aside. -->
			<div
				v-if="mode === 'speak' && awaitingAnswer"
				class="flex items-center justify-center gap-2 rounded-7 border border-outline-gray-2 px-3 py-2.5 text-p-sm text-ink-gray-6"
			>
				<span class="lucide-pointer size-4" aria-hidden="true" />
				{{ __('Tap your answer. We carry on talking after.') }}
			</div>
			<template v-else>
				<div
					v-if="mode !== 'speak' && quickReplies.length && !running && !draft"
					class="flex flex-wrap gap-2 pb-2"
				>
					<!-- A long suggestion wraps inside the panel instead of pushing it sideways. -->
					<Button
						v-for="reply in quickReplies"
						:key="reply"
						variant="outline"
						size="sm"
						class="h-auto min-h-7 max-w-full py-1 text-start [&>span]:whitespace-normal"
						:label="reply"
						:disabled="disabled"
						@click="send(reply)"
					/>
				</div>
				<div class="relative">
					<div
						v-if="commandMatches.length"
						role="listbox"
						:aria-label="__('Commands')"
						class="absolute inset-x-0 bottom-full z-10 mb-2 w-full max-w-sm rounded-7 border border-outline-gray-2 bg-surface-base p-1.5 shadow-xl"
					>
						<div class="px-2 py-1.5 text-p-xs text-ink-gray-6">
							{{ __('Ask {0} to', [assistantName]) }}
						</div>
						<button
							v-for="(command, i) in commandMatches"
							:key="command.name"
							type="button"
							role="option"
							:aria-selected="i === commandIndex"
							class="flex w-full items-center gap-3 rounded-4 px-2 py-2 text-start text-p-sm"
							:class="
								i === commandIndex
									? 'bg-surface-gray-2'
									: 'hover:bg-surface-gray-1'
							"
							@mousedown.prevent="runCommand(command)"
						>
							<span class="w-20 shrink-0 font-semibold text-ink-gray-9"
								>/{{ command.name }}</span
							>
							<span class="text-ink-gray-6">{{ command.label }}</span>
						</button>
					</div>
					<div
						class="flex flex-col gap-2 rounded-7 border border-outline-gray-3 bg-surface-base px-1.5 py-1.5 focus-within:border-outline-gray-4"
					>
						<div
							v-if="mode === 'speak'"
							class="flex flex-col items-center gap-2 py-1"
						>
							<Button
								size="lg"
								:variant="held ? 'solid' : 'subtle'"
								:theme="voiceTools.listening.value ? 'red' : 'gray'"
								:disabled="disabled"
								:aria-label="
									held ? __('Continue talking') : __('Pause the conversation')
								"
								@click="toggleListening"
							>
								<template #icon>
									<span
										class="size-6"
										:class="[
											held ? 'lucide-mic-off' : 'lucide-mic',
											voiceTools.listening.value ? 'animate-pulse' : '',
										]"
									/>
								</template>
							</Button>
							<!-- Their words appear here as they speak, and stay while the reply comes. -->
							<p
								class="min-h-5 max-w-md text-center text-p-sm"
								:class="heardWords ? 'text-ink-gray-8' : 'text-ink-gray-6'"
							>
								{{ micStatus }}
							</p>
							<ErrorMessage :message="voiceTools.error.value" />
						</div>
						<div v-else class="flex items-end gap-2">
							<Textarea
								v-model="draft"
								variant="ghost"
								class="flex-1 resize-none !text-p-lg sm:!text-p-base"
								:rows="2"
								:placeholder="composerPlaceholder"
								:disabled="disabled"
								:aria-label="placeholder"
								@keydown="onComposerKey"
							/>
							<!-- mb-1 puts the button's centre on the last line of text, and keeps it
							     at the bottom as the text grows. -->
							<template v-if="!modeSwitch">
								<!-- On a phone the placeholder needs the room, so Send is an icon there. -->
								<Button
									class="mb-1 sm:hidden"
									variant="solid"
									icon="lucide-send"
									:aria-label="__('Send')"
									:disabled="disabled || !draft.trim() || !!queued"
									@click="submit"
								/>
								<Button
									class="mb-1 hidden sm:inline-flex"
									variant="solid"
									:label="__('Send')"
									icon-right="lucide-send"
									:disabled="disabled || !draft.trim() || !!queued"
									@click="submit"
								/>
							</template>
						</div>
						<div v-if="modeSwitch" class="flex items-center gap-2">
							<TabButtons v-model="mode" :options="modes" />
							<span class="flex-1" />
							<Button
								v-if="mode !== 'speak'"
								variant="solid"
								:label="__('Send')"
								icon-right="lucide-send"
								:disabled="disabled || !draft.trim() || !!queued"
								@click="submit"
							/>
						</div>
					</div>
				</div>
			</template>
		</div>
	</div>
</template>

<script setup lang="ts">
import {
	computed,
	inject,
	nextTick,
	onBeforeUnmount,
	ref,
	toRef,
	unref,
	watch,
	type Ref,
} from 'vue'
import { Avatar, Button, ErrorMessage, TabButtons, Textarea } from 'frappe-ui'
import { useFrappe } from '@/data'
import { useMediaQuery } from '@vueuse/core'
// @ts-expect-error markdown-it ships no type declarations
import MarkdownIt from 'markdown-it'
import {
	KEEP_GOING,
	SENDING,
	MOMENT_RESULT,
	currentMoment as currentMomentCopy,
	momentKey,
	useFlowChat,
	type ChatMessage,
	type Moment,
} from '@/composables/useFlowChat'
import {
	preferredMode,
	rememberMode,
	setTranscribeSession,
	useVoice,
	type VoiceMode,
} from '@/composables/useVoice'
import { splitSentences, useSpeech } from '@/composables/useSpeech'
import { createSpeechFeed } from '@/composables/useSpeechFeed'
import dayjs from '@/utils/dayjs'
import MomentBlock from './moments/MomentBlock.vue'
import { safeUrl } from '@/utils/safeUrl'
import CharacterAvatar from './CharacterAvatar.vue'
import CitationPreview from './CitationPreview.vue'
import VoiceStage from './VoiceStage.vue'
import { type CharacterKey } from '@/utils/characters'
import {
	oneAsk,
	streamingShown,
	withoutNarration,
	afterTheAsk,
	asks,
} from '@/utils/oneQuestion'

const props = withDefaults(
	defineProps<{
		session: string | null | undefined
		assistantName?: string
		placeholder?: string
		emptyText?: string
		hideFirstMessage?: boolean
		disabled?: boolean
		readOnly?: boolean
		toolLabels?: Record<string, string>
		voice?: boolean
		/** Lumi or a cast member: draws their face and speaks in their voice. */
		character?: CharacterKey
		/** Send replies through this method instead of the plain Flow run. */
		runMethod?: string
		/** The conversation reached its goal: the `done` slot shows as its last message. */
		done?: boolean
		/** Hover actions on the assistant's messages. Replay needs `voice`; source shows only for cited answers. */
		messageActions?: ('simpler' | 'replay' | 'source')[]
		/** One-tap replies offered above the composer. */
		quickReplies?: string[]
		/** Typing "/" offers these; picking one sends its message. */
		commands?: { name: string; label: string; message: string }[]
		/** What the wait reads while a reply is on its way. */
		waitingText?: string
		/** Hold each turn to one question: what follows the first question waits for the
		 * server's check when the turn ends, and a turn that asked twice is shown rewritten. */
		oneQuestion?: boolean
	}>(),
	{
		assistantName: 'AI',
		placeholder: 'Type a message',
		emptyText: '',
		hideFirstMessage: false,
		disabled: false,
		readOnly: false,
		toolLabels: () => ({}),
		voice: false,
		done: false,
		messageActions: () => [],
		quickReplies: () => [],
		commands: () => [],
		waitingText: '',
		character: undefined,
		runMethod: undefined,
		oneQuestion: false,
	}
)

const emit = defineEmits<{
	/** What the learner has sent so far, in order. */
	messages: [replies: string[]]
	moment: [payload: Record<string, unknown>]
}>()

const markdown = new MarkdownIt({ linkify: true, breaks: true })
// Blank lines split a reply into separate chat messages; a list stays whole with its lead-in.
const paragraphs = (text: string): string[] =>
	(text || '')
		.split(/\n{2,}(?![ \t]*(?:[-*+]|\d+\.)\s)/)
		.map((part) => part.trim())
		.filter(Boolean)
// A citation like [Policy · p.3] becomes a link that opens the document at that page.
const sourceLink = inject<((source: string) => string | null) | null>(
	'sourceLink',
	null
)
// Citations show only on a compliance course. Elsewhere the learner knows Lumi, not the
// documents, so a "[Guide title]" left in a reply is taken out.
const citations = inject<Ref<boolean> | boolean>('showCitations', true)
const uncited = (text: string): string =>
	unref(citations) ? text : text.replace(/[ \t]*\[[^[\]\n]{3,160}\](?!\()/g, '')
const render = (rawText: string): string => {
	const text = uncited(rawText || '')
	const linked = sourceLink
		? (text || '').replace(
				/\[([^[\]]+? · p\.\d+(?:[-–]\d+)?(?:,\s*p\.\d+(?:[-–]\d+)?)*)\](?!\()/g,
				(match, source) => {
					const url = sourceLink(source)
					return url ? `[${source}](${url})` : match
				}
		  )
		: text || ''
	return markdown.render(linked)
}

const {
	messages: savedMessages,
	turn: currentTurn,
	results,
	partial: streamedText,
	activeTool,
	running,
	error,
	loading,
	send: sendRaw,
} = useFlowChat(toRef(props, 'session'), {
	hideFirstMessage: props.hideFirstMessage,
	runMethod: props.runMethod,
})

// One question per turn, applied as the words arrive with the same rules the server checks a
// finished turn by (utils/oneQuestion.ts), so a question shows and is spoken the moment it is
// written. What the server returns from its check wins wherever it differs.
const checking = ref(false)
const checked = ref<Record<string, string>>({})
const shownText = computed(() => {
	const shown = new Map<string, string>()
	if (!props.oneQuestion) return shown
	const asked = new Set<number>()
	for (const message of savedMessages.value) {
		if (message.role !== 'assistant') continue
		const plain = withoutNarration(message.text)
		const text =
			checked.value[message.text.trim()] ??
			(asked.has(message.turn) ? afterTheAsk(plain) : oneAsk(plain))
		if (asks(text)) asked.add(message.turn)
		shown.set(message.key, text)
	}
	return shown
})
// What Lumi writes before an exercise gets the screen to itself for a while: the exercise
// waits, so the learner reads the explanation before they are asked again. That holds after
// an exercise answer and after a typed one alike. Only the typed chat holds it; the voice
// stage already waits for the voice to finish.
// The wait counts from when her words showed, not from when the exercise arrived: she writes
// the exercise after her words, and that time is reading time already spent. Each new stream of
// words in a turn starts the count again, so a slow tool between two lines does not use it up.
const NEXT_EXERCISE_WAIT_MS = 7000
const heldMoments = ref<Set<string>>(new Set())
const seenMoments = new Set<string>()
const holdTimers: number[] = []
const wordsShownAt = new Map<number, number>()
const noteWords = (turn: number, again = false) => {
	if (again || !wordsShownAt.has(turn)) wordsShownAt.set(turn, Date.now())
}
// A line that never streamed, such as one after the turn has asked its question, shows only once
// it is saved: the learner starts reading it then. One that streamed was counted as it began.
const savedWordsSeen = new Set<string>()
let lastStreamed = ''
// Turns and message keys count from 1 in every conversation: one started over must not read the
// old ones.
watch(
	() => props.session,
	() => {
		wordsShownAt.clear()
		savedWordsSeen.clear()
		lastStreamed = ''
	}
)
const noteSavedWords = () => {
	for (const message of savedMessages.value) {
		if (message.role !== 'assistant' || savedWordsSeen.has(message.key))
			continue
		savedWordsSeen.add(message.key)
		const text = (shownText.value.get(message.key) ?? message.text).trim()
		const streamed = lastStreamed.trim().slice(0, 40)
		if (text && primed.value && !(streamed && text.startsWith(streamed)))
			noteWords(message.turn, true)
	}
}
watch(() => savedMessages.value.map((message) => message.key), noteSavedWords)
const turnOf = (id: string) =>
	savedMessages.value.find((message) =>
		message.moments.some((item) => item.id === id)
	)?.turn ?? currentTurn.value
const comesWithWords = (id: string) => {
	const own = savedMessages.value.find((message) =>
		message.moments.some((item) => item.id === id)
	)
	// By what the chat shows: a line it hides, such as a handover to the exercise, is nothing
	// to read, so the exercise does not wait for it.
	return savedMessages.value.some(
		(message) =>
			message.role === 'assistant' &&
			message.turn === own?.turn &&
			(shownText.value.get(message.key) ?? message.text).trim()
	)
}
watch(
	() => savedMessages.value.flatMap((m) => m.moments.map((item) => item.id)),
	(ids) => {
		noteSavedWords()
		for (const id of ids) {
			if (seenMoments.has(id)) continue
			seenMoments.add(id)
			if (!primed.value || mode.value === 'speak' || !comesWithWords(id))
				continue
			const turn = turnOf(id)
			noteWords(turn)
			const wait =
				NEXT_EXERCISE_WAIT_MS - (Date.now() - wordsShownAt.get(turn)!)
			if (wait <= 0) continue
			heldMoments.value = new Set(heldMoments.value).add(id)
			holdTimers.push(
				window.setTimeout(() => {
					const left = new Set(heldMoments.value)
					left.delete(id)
					heldMoments.value = left
				}, wait)
			)
		}
	}
)
onBeforeUnmount(() => holdTimers.forEach((timer) => clearTimeout(timer)))
const holdingNext = computed(() => heldMoments.value.size > 0)
const messages = computed(() =>
	savedMessages.value
		.map((message) => {
			const text = shownText.value.get(message.key) ?? message.text
			const moments = holdingNext.value
				? message.moments.filter((item) => !heldMoments.value.has(item.id))
				: message.moments
			return text === message.text && moments === message.moments
				? message
				: { ...message, text, moments }
		})
		.filter(
			(message) =>
				message.text || message.moments.length || message.role === 'user'
		)
)
// Whether the turn being written has already asked its question.
const turnAsked = computed(() =>
	messages.value.some(
		(message) =>
			message.role === 'assistant' &&
			message.turn === currentTurn.value &&
			asks(message.text)
	)
)
// What the turn being written has said so far, in its finished messages.
const turnTold = computed(() =>
	messages.value
		.filter(
			(message) =>
				message.role === 'assistant' && message.turn === currentTurn.value
		)
		.map((message) => message.text)
		.join('\n')
)
const streaming = computed(() =>
	props.oneQuestion
		? streamingShown(
				streamedText.value,
				turnAsked.value,
				turnTold.value,
				props.character === 'lumi'
		  )
		: { text: streamedText.value, complete: false }
)
const partial = computed(() => streaming.value.text)
const { call } = useFrappe()
watch(partial, (text, before) => {
	if (!text.trim()) return
	lastStreamed = text
	if (!(before || '').trim()) noteWords(currentTurn.value, true)
})
const checkTurn = async () => {
	if (!props.oneQuestion || !props.session) return
	checking.value = true
	try {
		const { message: turn } = await call.post<{
			message: { shown?: Record<string, string>; stalled?: boolean } | null
		}>('lms.lms.ai.api.checked_turn', { session: props.session })
		checked.value = { ...checked.value, ...(turn?.shown || {}) }
		// A lesson turn that left nothing to answer would leave the learner waiting: the tutor
		// is nudged once to carry on. The server never flags the turn after a nudge.
		if (turn?.stalled) nudgeSoon()
	} catch {
		// Without the check the turn shows as written: better than holding it back.
	} finally {
		checking.value = false
	}
}
watch(running, (busy, was) => {
	if (was && !busy) void checkTurn()
})

const draft = ref('')
const scroller = ref<HTMLElement | null>(null)

const user = inject<{ data?: { full_name?: string; user_image?: string } }>(
	'$user',
	{}
)
const userName = computed(() => user.data?.full_name || __('You'))
const userImage = computed(() => user.data?.user_image)

// A page that names its wait keeps that name whatever tool runs, so the learner reads one
// steady line instead of the tool of the moment.
const waitingLabel = computed(() =>
	holdingNext.value && !(running.value && !partial.value)
		? __('Your next exercise is on its way')
		: props.waitingText ||
		  (activeTool.value
				? toolLabel.value
				: __('{0} is typing', [props.assistantName]))
)
// A phone has room for the short prompt only; the "/" hint would wrap onto a second line.
const narrow = useMediaQuery('(max-width: 639px)')
const composerPlaceholder = computed(() =>
	props.commands.length && !narrow.value
		? __('{0}, or type / for commands', [props.placeholder])
		: props.placeholder
)

const toolLabel = computed(() =>
	activeTool.value
		? props.toolLabels[activeTool.value] || __('Working…')
		: __('Thinking…')
)

const voiceTools = useVoice()
watch(() => props.session, setTranscribeSession, { immediate: true })
const mode = ref<VoiceMode>(
	props.voice && voiceTools.canListen && preferredMode() === 'speak'
		? 'speak'
		: 'type'
)
// Type and Speak tabs, only where the voice can listen; without them the composer is one row.
const modeSwitch = computed(() => props.voice && voiceTools.canListen)
const modes = [
	{ label: __('Type'), value: 'type' },
	{ label: __('Speak'), value: 'speak' },
]

// Hands-free: the mic opens on its own whenever it is the learner's turn, so the
// conversation flows without a tap per reply. The button pauses and resumes it.
const speech = useSpeech()
const held = ref(false)

// Paused means silent: the voice stops and nothing new is said until the learner taps again,
// when it says whatever arrived meanwhile and then listens.
const toggleListening = () => {
	if (held.value) {
		held.value = false
		feed.resume(assistantReplies())
		if (!speech.speaking.value) voiceTools.listen(sendSpoken)
	} else {
		held.value = true
		feed.pause()
		speech.stop()
		voiceTools.stopListening()
	}
}

// Whether the saved messages have loaded; set by the history watcher below.
const primed = ref(false)
watch(
	() =>
		[
			mode.value,
			speech.speaking.value,
			running.value,
			voiceTools.listening.value,
			voiceTools.transcribing.value,
			primed.value,
			checking.value,
		] as const,
	([
		currentMode,
		speakingNow,
		busy,
		listening,
		transcribing,
		loaded,
		beingChecked,
	]) => {
		// Until the saved messages are in and the last reply is queued to be said again, the
		// mic would open over the voice and hear it as the learner.
		if (
			!loaded ||
			beingChecked ||
			currentMode !== 'speak' ||
			held.value ||
			speakingNow ||
			busy ||
			listening ||
			transcribing ||
			// An exercise waiting for its tap, on stage or about to be: the mic stays shut.
			awaitingAnswer.value ||
			!!currentMoment.value
		)
			return
		if (props.disabled || props.readOnly) return
		// A denied microphone or a failing engine would otherwise reopen in a loop;
		// the error stays on screen and the mic button retries.
		if (voiceTools.error.value) {
			held.value = true
			return
		}
		if (messages.value.length) voiceTools.listen(sendSpoken)
	}
)

// What the voice says. A turn reaches the page as streamed words, as saved replies and as
// replies held to one question; the feed says each of its sentences once, whichever copy
// arrives first, so nothing is read twice. The voice starts on the first finished sentence
// of a streaming reply instead of waiting for all of it.
const feed = createSpeechFeed((text) =>
	speech.enqueue(text, props.character || 'lumi')
)
const assistantReplies = () =>
	messages.value
		.filter((message) => message.role === 'assistant')
		.map((message) => ({ key: message.key, text: message.text }))
const voiceOn = () => mode.value === 'speak' && primed.value

watch(partial, (text) => {
	if (!voiceOn()) return
	// A stream that ends on its finished question is complete: the question goes out now.
	feed.streaming(text, streaming.value.complete)
})
// Reopening a conversation must not read the whole history aloud. Once the saved messages
// have loaded, they count as heard, except the last reply when it is still waiting for an
// answer: that one is said again, so the learner knows where they left off.
watch(loading, async (busy, was) => {
	// The first load to finish is the saved history; anything after it is new.
	if (primed.value || busy || !was) return
	// A finished turn waiting on screen, such as an opening written ahead, is checked before
	// it is said.
	if (!running.value) await checkTurn()
	const last = messages.value[messages.value.length - 1]
	const again = !running.value && last?.role === 'assistant' ? last.key : null
	feed.newTurn(
		assistantReplies()
			.map((reply) => reply.key)
			.filter((key) => key !== again)
	)
	primed.value = true
	if (voiceOn()) feed.settled(assistantReplies())
})
watch(
	() =>
		[
			messages.value.map((m) => `${m.key}:${m.text.length}`).join(),
			running.value,
			checking.value,
		] as const,
	() => {
		if (voiceOn()) feed.settled(assistantReplies())
	}
)
// Once the voice has finished, the stage keeps the last thing said, usually the question, so the
// learner can read it again while they answer. Never before: a line shown ahead of the voice
// reads as a different sentence from the one being said.
const voiceIdle = computed(
	() =>
		!running.value &&
		!checking.value &&
		!speech.speaking.value &&
		speech.remaining.value === 0 &&
		allSaid()
)
const lastLine = computed(() => {
	const reply = messages.value.findLast(
		(message) =>
			message.role === 'assistant' &&
			message.text &&
			message.turn === currentTurn.value
	)
	return reply ? splitSentences(reply.text).at(-1) || '' : ''
})
// Whether everything written so far has gone to the voice.
const allSaid = () => mode.value !== 'speak' || feed.allSaid(assistantReplies())
watch(mode, (value) => {
	rememberMode(value)
	// Switching to the voice must not read out what is already on screen.
	feed.newTurn(assistantReplies().map((reply) => reply.key))
	if (value === 'type') speech.stop()
})

// Every message from the learner starts a turn; what was said before it is never said again.
// A keep-going nudge continues the same turn, so it goes straight out.
const send = (text: string, options: { spoken?: boolean } = {}) => {
	cancelNudge()
	feed.newTurn(messages.value.map((message) => message.key))
	timing.start()
	return sendRaw(text, options)
}
// What the learner said aloud, sent as their reply.
const sendSpoken = (text: string) => send(text, { spoken: true })

// How long each turn takes to reach the learner, in the console, when a developer turns it on
// with localStorage['lms.goals.timing'] = '1'. Off, it records nothing.
const timing = (() => {
	let on = false
	try {
		on = window.localStorage.getItem('lms.goals.timing') === '1'
	} catch {
		on = false
	}
	let sent = 0
	let marks: Record<string, number> = {}
	const mark = (name: string) => {
		if (on && sent && marks[name] === undefined)
			marks[name] = Math.round(performance.now() - sent)
	}
	watch(streamedText, (text) => text && mark('first words'))
	watch(speech.speaking, (speaking) => speaking && mark('voice starts'))
	watch(running, (busy, was) => {
		if (!on || !sent || busy || !was) return
		mark('turn ends')
		console.info('[Lumi timing] ms after sending', { ...marks })
		sent = 0
	})
	return {
		start() {
			if (!on) return
			sent = performance.now()
			marks = {}
		},
	}
})()

// The stage shows one activity at a time: the newest, until it is answered. An older one left
// unanswered was replaced before it was answered, so it never comes back.
const currentMoment = computed(() => {
	const newest = messages.value.flatMap((message) => message.moments).at(-1)
	return newest && !results.value[newest.id] ? newest : null
})

// What the stage shows: while the voice is still explaining, the answered exercise stays
// up and the next one waits, so the learner listens instead of reading ahead. The next one
// appears the moment the voice has said everything written before it; the turn's last
// model call, which only closes the turn, is not waited for.
const shownMoment = ref<Moment | null>(null)
watch(
	() =>
		[
			currentMoment.value,
			speech.speaking.value,
			speech.remaining.value,
			messages.value.map((m) => `${m.key}:${m.text.length}`).join(),
			// A reopened lesson counts its history as heard only once it has loaded: an exercise
			// still waiting for its answer must then come up, or the learner has nothing to tap.
			primed.value,
			mode.value,
			held.value,
			running.value,
			checking.value,
		] as const,
	([target, speakingNow, left]) => {
		if (target === shownMoment.value) return
		// An answered exercise stays up, marked, until the tutor has finished reacting to it:
		// the learner hears about their answer while they can still see it.
		const reacting =
			!target && !!shownMoment.value && (running.value || checking.value)
		if (!speakingNow && left === 0 && allSaid() && !reacting)
			shownMoment.value = target
	},
	{ immediate: true }
)

// The stage keeps the exercise it showed first; its copy in the messages is the current one,
// which carries a key Lumi fixed since.
const stageMoment = computed(() =>
	currentMomentCopy(messages.value, shownMoment.value)
)

// An exercise is answered by tapping, so the mic waits instead of recording silence.
const awaitingAnswer = computed(
	() => !!shownMoment.value && !results.value[shownMoment.value.id]
)

// A turn without a question mark can still invite an answer ("tell me, I'm listening"), so
// the nudge waits: once the voice has finished, the learner has a few quiet seconds, and
// anything they type, say or send in that time means they are answering.
const NUDGE_AFTER_MS = 6000
let nudgeTimer: ReturnType<typeof setTimeout> | null = null
const cancelNudge = () => {
	if (nudgeTimer) clearTimeout(nudgeTimer)
	nudgeTimer = null
}
const nudgeSoon = () => {
	cancelNudge()
	nudgeTimer = setTimeout(() => {
		nudgeTimer = null
		if (speech.speaking.value) return nudgeSoon()
		const answering =
			draft.value.trim() ||
			voiceTools.transcribing.value ||
			running.value ||
			awaitingAnswer.value
		if (answering) return
		if (voiceTools.listening.value) voiceTools.stopListening()
		void sendRaw(KEEP_GOING)
	}, NUDGE_AFTER_MS)
}
watch(draft, (text) => text.trim() && cancelNudge())
onBeforeUnmount(cancelNudge)
watch(awaitingAnswer, (waiting) => {
	if (!waiting) return
	if (voiceTools.listening.value) voiceTools.stopListening()
	// A mic hiccup from before the exercise is old news once it is up.
	voiceTools.error.value = null
})

const heardWords = computed(() => {
	const words = voiceTools.transcript.value
	if (!words) return ''
	const live = voiceTools.listening.value || voiceTools.transcribing.value
	return live || running.value ? words : ''
})
const micStatus = computed(() => {
	if (held.value) return __('Paused. Tap the mic when you want to continue.')
	if (heardWords.value) return heardWords.value
	if (voiceTools.listening.value) return __('Listening…')
	if (voiceTools.transcribing.value) return __('Noting that down…')
	if (awaitingAnswer.value)
		return __('Answer the exercise, then we keep talking')
	if (speech.speaking.value) return __('Tap the mic to pause')
	return running.value ? __('Thinking…') : ''
})

// The tutor reads the answer as a hidden message and replies to it.
const answerMoment = (payload: Record<string, unknown>) => {
	if (running.value || results.value[payload.id as string]) return
	// Answering is the learner back at it: a pause ends, so they hear the reaction.
	if (held.value) {
		held.value = false
		feed.resume(assistantReplies())
	}
	voiceTools.transcript.value = ''
	emit('moment', payload)
	send(MOMENT_RESULT + JSON.stringify(payload))
}

// "/" opens the commands; typing narrows them, arrows move, Enter or Tab picks.
const commandIndex = ref(0)
const commandMatches = computed(() => {
	const text = draft.value
	if (!props.commands.length || !text.startsWith('/') || /\s/.test(text))
		return []
	const query = text.slice(1).toLowerCase()
	return props.commands.filter((command) => command.name.startsWith(query))
})
watch(commandMatches, () => (commandIndex.value = 0))

const runCommand = (command: { message: string }) => {
	draft.value = ''
	if (running.value || props.disabled) return
	send(command.message)
}

const onComposerKey = (event: KeyboardEvent) => {
	const matches = commandMatches.value
	if (matches.length) {
		if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
			event.preventDefault()
			const step = event.key === 'ArrowDown' ? 1 : -1
			commandIndex.value =
				(commandIndex.value + step + matches.length) % matches.length
			return
		}
		if (event.key === 'Enter' || event.key === 'Tab') {
			event.preventDefault()
			runCommand(matches[commandIndex.value])
			return
		}
		if (event.key === 'Escape') {
			draft.value = ''
			return
		}
	}
	if (event.key === 'Enter' && !event.shiftKey) {
		event.preventDefault()
		submit()
	}
}

// Only Lumi's latest message can be said simpler: an older one, or the line above an exercise,
// took the talk back to a point the learner had already passed.
const canSimplify = (message: ChatMessage) => {
	if (!props.messageActions.includes('simpler') || message.moments?.length)
		return false
	const latest = messages.value
		.filter((item) => item.role === 'assistant' && item.text)
		.at(-1)
	return latest?.key === message.key
}

const saySimpler = () => {
	if (running.value || props.disabled) return
	send(__('Can you say that more simply?'))
}

const replay = (message: ChatMessage) => {
	speech.stop()
	speech.enqueue(message.text, props.character || 'lumi')
}

// The first cited document in the message, opened at its page.
const sourceOf = (message: ChatMessage): string | undefined => {
	if (!sourceLink || !unref(citations)) return undefined
	const cited = message.text.match(
		/\[([^[\]]+? · p\.\d+(?:[-–]\d+)?(?:,\s*p\.\d+(?:[-–]\d+)?)*)\]/
	)
	return (cited && sourceLink(cited[1])) || undefined
}

// A reply typed while the tutor is still answering waits, and goes as soon as the turn ends.
const queued = ref('')
const submit = () => {
	const text = draft.value.trim()
	if (!text || props.disabled) return
	draft.value = ''
	if (running.value) queued.value = text
	else send(text)
}
watch(running, (busy) => {
	if (busy || !queued.value) return
	const text = queued.value
	queued.value = ''
	send(text)
})

// The replies the server holds. One still on its way is on screen but not counted: a role-play
// that counted it could offer its grade before the last reply was part of the conversation.
const taken = computed(() =>
	messages.value
		.filter((message) => message.role === 'user' && message.key !== SENDING)
		.map((message) => message.text)
)
watch(
	() => [
		messages.value.length,
		taken.value.length,
		partial.value,
		running.value,
		props.done,
	],
	async () => {
		emit('messages', taken.value)
		await nextTick()
		scroller.value?.scrollTo({ top: scroller.value.scrollHeight })
	}
)

defineExpose({ send })
</script>
