<template>
	<div class="flex flex-col gap-4">
		<div v-if="stage !== 'result'" class="flex min-h-0 flex-1 flex-col">
			<!-- The strip names who they talk to and where the lesson sits, from the brief on. -->
			<div
				class="flex flex-wrap items-center gap-3 border-b border-outline-gray-1 px-4 py-3 sm:px-6"
			>
				<span class="relative shrink-0">
					<CharacterAvatar
						v-if="isCastKey(content.cast)"
						:who="content.cast"
						:label="characterName"
						class="size-8"
					/>
					<Avatar v-else :label="characterName" size="lg" />
					<span
						class="absolute -bottom-0.5 -end-0.5 size-2.5 rounded-full border-2 border-outline-base bg-surface-green-5"
						aria-hidden="true"
					/>
				</span>
				<div class="min-w-0 flex-1">
					<div class="truncate text-p-base font-semibold text-ink-gray-9">
						{{ characterName }}
					</div>
					<div class="truncate text-p-xs text-ink-gray-6">
						{{
							[
								content.character_role || __('role-play'),
								stage !== 'chat'
									? stepLabel
									: points.length
									? ''
									: __('{0} of {1} replies', [turns, exchanges]),
							]
								.filter(Boolean)
								.join(' · ')
						}}<!-- Wide screens show the trait in the side panel; a phone has no panel. -->
						<span v-if="temperament && stage === 'chat'">
							· {{ temperament }}</span
						>
					</div>
				</div>
				<!-- The brief folds into this during the chat: the task and what counts open from
				     here, so the conversation keeps the page's width. -->
				<Popover v-if="stage === 'chat'" side="bottom" align="end">
					<template #trigger="{ open }">
						<button
							type="button"
							class="flex items-center gap-2 rounded-4 border border-outline-gray-2 px-2.5 py-1.5 text-p-xs text-ink-gray-8 hover:bg-surface-gray-1"
							:aria-expanded="open"
						>
							<ProgressTiles
								v-if="points.length"
								:done="covered.length"
								:total="points.length"
								:label="
									__('{0} of {1} points covered').format(
										covered.length,
										points.length
									)
								"
							/>
							<span v-else>{{ __('Your task') }}</span>
							<span
								class="size-3.5"
								:class="open ? 'lucide-chevron-up' : 'lucide-chevron-down'"
								aria-hidden="true"
							/>
						</button>
					</template>
					<template #default>
						<div
							class="flex w-[340px] max-w-[calc(100vw-2rem)] flex-col gap-5 p-4"
						>
							<div v-if="youAre">
								<div class="text-p-xs text-ink-gray-6">{{ __('You are') }}</div>
								<p class="mt-1 text-p-sm text-ink-gray-8">{{ youAre }}</p>
							</div>
							<div v-if="content.learner_task">
								<div class="text-p-xs text-ink-gray-6">
									{{ __('Your task') }}
								</div>
								<p class="mt-1 text-p-sm text-ink-gray-8">
									{{ content.learner_task }}
								</p>
							</div>
							<div v-if="content.criteria?.length">
								<div class="text-p-xs text-ink-gray-6">
									{{ __('What counts') }}
								</div>
								<ul class="mt-1.5 space-y-1.5">
									<li
										v-for="(criterion, i) in content.criteria"
										:key="criterion"
										class="flex items-start gap-2 text-p-sm"
										:class="
											covered.includes(i)
												? 'text-ink-gray-9'
												: 'text-ink-gray-8'
										"
									>
										<span
											class="mt-0.5 size-4 shrink-0"
											:class="
												covered.includes(i)
													? 'lucide-circle-check text-ink-green-6'
													: 'lucide-circle text-ink-gray-5'
											"
											:aria-label="
												covered.includes(i) ? __('Covered') : undefined
											"
										/>
										{{ criterion }}
									</li>
								</ul>
							</div>
						</div>
					</template>
				</Popover>
				<Button
					v-if="
						stage === 'chat' && !points.length && !ended && turns >= MIN_REPLIES
					"
					:loading="finishing"
					:label="__('I\'m done')"
					@click="finish"
				/>
				<slot name="actions" />
			</div>
			<div class="flex min-h-0 flex-1">
				<div
					v-if="stage === 'brief'"
					class="flex min-w-0 flex-1 flex-col overflow-y-auto"
				>
					<!-- One column before the chat: the scene, the task, what counts and the character. -->
					<div
						class="flex w-full max-w-[820px] flex-col gap-5 px-4 py-6 sm:px-6"
					>
						<p v-if="content.setting" class="text-p-base text-ink-gray-8">
							{{ content.setting }}
						</p>
						<div v-if="content.learner_task">
							<div class="text-p-xs text-ink-gray-6">{{ __('Your task') }}</div>
							<p class="mt-1 text-p-sm text-ink-gray-8">
								{{ content.learner_task }}
							</p>
						</div>
						<div v-if="content.criteria?.length">
							<div class="text-p-xs text-ink-gray-6">
								{{ __('What counts') }}
							</div>
							<ul class="mt-1.5 space-y-1.5">
								<li
									v-for="criterion in content.criteria"
									:key="criterion"
									class="text-p-sm text-ink-gray-8"
								>
									{{ criterion }}
								</li>
							</ul>
						</div>
						<div v-if="temperament">
							<div class="text-p-xs text-ink-gray-6">
								{{ __('What {0} is like').format(characterName) }}
							</div>
							<p class="mt-1 text-p-sm text-ink-gray-8">{{ temperament }}</p>
						</div>
						<div
							class="flex flex-col gap-4 border-t border-outline-gray-1 pt-5 sm:flex-row sm:items-center"
						>
							<p class="flex-1 text-p-sm text-ink-gray-6">
								{{
									__(
										points.length
											? 'Reply in your own words, the way you would for real. The conversation goes on until you have covered every point that counts.'
											: 'Reply in your own words, the way you would for real. You get {0} replies, and can press "I\'m done" after your second.',
										[exchanges]
									)
								}}
							</p>
							<Button
								variant="solid"
								class="self-end sm:self-auto"
								:loading="starting"
								@click="start"
							>
								<template #prefix
									><span class="lucide-messages-square size-4"
								/></template>
								{{ __('Start the conversation') }}
							</Button>
						</div>
					</div>
				</div>
				<div v-else class="flex min-w-0 flex-1 flex-col">
					<FlowChat
						:session="session"
						:assistant-name="characterName"
						:character="isCastKey(content.cast) ? content.cast : undefined"
						:placeholder="__('Reply to {0}').format(characterName)"
						hide-first-message
						voice
						:read-only="ended"
						run-method="lms.lms.ai.api.roleplay_reply"
						one-question
						@messages="onMessages"
					>
						<template v-if="sceneLine" #before>
							<p class="pb-3 text-center text-p-xs text-ink-gray-6">
								{{ sceneLine }}
							</p>
						</template>
					</FlowChat>
					<div
						v-if="ended"
						class="mx-auto w-full max-w-[820px] px-4 pb-4 sm:px-6 sm:pb-5"
					>
						<div
							class="flex flex-wrap items-center justify-between gap-3 rounded-7 border border-outline-gray-2 bg-surface-gray-1 px-4 py-3"
						>
							<span class="text-p-sm text-ink-gray-7">
								{{
									allCovered
										? __(
												'You covered every point. See how you did with {0}.'
										  ).format(characterName)
										: __(
												"That's all your replies. See how you did with {0}."
										  ).format(characterName)
								}}
							</span>
							<Button
								variant="solid"
								:loading="finishing"
								:label="__('See how I did')"
								@click="finish"
							/>
						</div>
					</div>
				</div>
			</div>
		</div>

		<div v-if="stage === 'result' && $slots.actions" class="flex justify-end">
			<slot name="actions" />
		</div>
		<div
			v-if="stage === 'result'"
			class="rounded-7 border border-outline-gray-2 bg-surface-base p-5"
		>
			<div v-if="evidence?.status === 'Graded'">
				<div class="flex items-center gap-4">
					<div
						class="flex size-14 shrink-0 items-center justify-center rounded-full text-lg-semibold"
						:class="
							evidence.passed
								? 'bg-surface-green-1 text-ink-green-7'
								: 'bg-surface-amber-1 text-ink-amber-7'
						"
					>
						{{ evidence.score }}%
					</div>
					<div class="min-w-0">
						<div class="text-lg-semibold text-ink-gray-9">
							{{
								evidence.passed
									? __('Nicely handled')
									: __('Good practice, one more go?')
							}}
						</div>
						<div class="mt-0.5 text-p-sm text-ink-gray-6">
							{{
								evidence.passed
									? __(
											'You scored {0}%. The passing percentage is {1}%.'
									  ).format(evidence.score, passMark)
									: __(
											'You scored {0}%. The passing percentage is {1}%. Try once more with the tip below.'
									  ).format(evidence.score, passMark)
							}}
						</div>
					</div>
				</div>

				<div
					v-if="feedbackParts.well || feedbackParts.next"
					class="mt-5 grid grid-cols-1 gap-3 sm:grid-cols-2"
				>
					<div
						v-if="feedbackParts.well"
						class="rounded-5 bg-surface-gray-1 p-3"
					>
						<div
							class="mb-1 flex items-center gap-1.5 text-p-sm-medium text-ink-gray-9"
						>
							<span class="lucide-circle-check size-4 text-ink-green-6" />
							{{ __('What went well') }}
						</div>
						<p class="text-p-sm text-ink-gray-7">{{ feedbackParts.well }}</p>
					</div>
					<div
						v-if="feedbackParts.next"
						class="rounded-5 bg-surface-gray-1 p-3"
					>
						<div
							class="mb-1 flex items-center gap-1.5 text-p-sm-medium text-ink-gray-9"
						>
							<span class="lucide-lightbulb size-4 text-ink-amber-6" />
							{{ __('Try next time') }}
						</div>
						<p class="text-p-sm text-ink-gray-7">{{ feedbackParts.next }}</p>
					</div>
				</div>

				<div v-if="evidence.criteria?.length" class="mt-5">
					<div class="mb-2 flex items-center justify-between">
						<span class="text-p-sm-medium text-ink-gray-9">{{
							__('How you did')
						}}</span>
						<Button
							v-if="evidence.criteria.some((row: any) => row.evidence)"
							variant="ghost"
							size="sm"
							@click="showQuotes = !showQuotes"
						>
							<template #suffix>
								<span
									class="size-3.5"
									:class="
										showQuotes ? 'lucide-chevron-up' : 'lucide-chevron-down'
									"
								/>
							</template>
							{{
								showQuotes ? __('Hide what you said') : __('Show what you said')
							}}
						</Button>
					</div>
					<ul class="divide-y divide-outline-gray-1">
						<li
							v-for="row in evidence.criteria"
							:key="row.criterion"
							class="py-2.5"
						>
							<div class="flex items-center gap-4 text-p-sm">
								<span class="min-w-0 flex-1 text-ink-gray-8">{{
									row.criterion
								}}</span>
								<Progress :value="row.score" size="sm" class="w-28 sm:w-40" />
								<span
									class="w-10 text-end"
									:class="
										row.score >= passMark
											? 'text-ink-gray-6'
											: 'text-ink-amber-7'
									"
									>{{ row.score }}%</span
								>
							</div>
							<p
								v-if="showQuotes && row.evidence"
								class="mt-1 text-p-xs text-ink-gray-6"
							>
								{{ __('You said: {0}').format(plainQuote(row.evidence)) }}
							</p>
						</li>
					</ul>
				</div>

				<div class="mt-5 flex flex-wrap items-center justify-end gap-2">
					<Button @click="restart">{{ __('Try again') }}</Button>
					<Button variant="solid" @click="emit('next')">{{
						__('Continue')
					}}</Button>
				</div>
			</div>
			<div
				v-else-if="evidence?.grading_stalled"
				class="flex flex-wrap items-center justify-between gap-3"
				role="status"
			>
				<div class="min-w-0">
					<div class="text-lg-semibold text-ink-gray-9">
						{{ __('Your result is taking too long') }}
					</div>
					<p class="mt-0.5 text-p-sm text-ink-gray-6">
						{{
							__(
								'Your conversation is saved. Send it again to get your result.'
							)
						}}
					</p>
				</div>
				<Button
					variant="solid"
					:loading="finishing"
					:label="__('Send again')"
					@click="finish"
				/>
			</div>
			<div v-else class="flex flex-col gap-5" role="status" aria-live="polite">
				<div class="flex items-center gap-4">
					<CharacterAvatar
						v-if="isCastKey(content.cast)"
						:who="content.cast"
						:label="characterName"
						class="size-14 shrink-0"
					/>
					<div class="min-w-0">
						<div
							class="flex items-center gap-2 text-lg-semibold text-ink-gray-9"
						>
							<LoadingIndicator class="size-4 text-ink-gray-6" />
							{{ __('Looking at how it went') }}
						</div>
						<div class="mt-0.5 text-p-sm text-ink-gray-6">
							{{
								__(
									'Reading your conversation with {0}. This takes about half a minute.'
								).format(characterName)
							}}
						</div>
					</div>
				</div>
				<!-- The shape of the result, so the wait shows what is coming. -->
				<div class="grid grid-cols-1 gap-3 sm:grid-cols-2" aria-hidden="true">
					<div class="h-20 animate-pulse rounded-5 bg-surface-gray-1" />
					<div class="h-20 animate-pulse rounded-5 bg-surface-gray-1" />
				</div>
				<ul class="space-y-3" aria-hidden="true">
					<li
						v-for="criterion in content.criteria || []"
						:key="criterion"
						class="flex items-center gap-4 text-p-sm text-ink-gray-6"
					>
						<span class="min-w-0 flex-1">{{ criterion }}</span>
						<span
							class="h-1.5 w-28 animate-pulse rounded-full bg-surface-gray-2 sm:w-40"
						/>
					</li>
				</ul>
			</div>
		</div>
	</div>
</template>

<script setup lang="ts">
import { lessonApi } from '@/utils/lessonApi'
import { computed, inject, onBeforeUnmount, ref, watch } from 'vue'
import {
	Avatar,
	Button,
	LoadingIndicator,
	Popover,
	Progress,
	toast,
} from 'frappe-ui'
import type { Socket } from 'socket.io-client'
import { useDebounceFn } from '@vueuse/core'
import FlowChat from '@/components/AI/FlowChat.vue'
import CharacterAvatar from '@/components/AI/CharacterAvatar.vue'
import ProgressTiles from '@/components/AI/ProgressTiles.vue'
import { useOpening } from '@/composables/useOpening'
import { useFrappe } from '@/data'
import { preferredMode, useVoice } from '@/composables/useVoice'
import { CAST_NAMES, castTrait, isCastKey } from '@/utils/characters'
import { countsAsReply } from '@/utils/lessonChat'
import { resourceErrorMessage } from '@/utils/resource'

const props = withDefaults(
	defineProps<{
		activity: Record<string, any>
		lesson: string
		/** "Lesson 2 of 4", for the strip before the chat starts. */
		stepLabel?: string
	}>(),
	{ stepLabel: '' }
)
const emit = defineEmits<{
	next: []
	refresh: []
	stage: [stage: string]
}>()
const socket = inject<Socket>('$socket')

const content = computed(() => props.activity.content)

// A few words on who they are talking to, such as "Sceptical and precise", without opening
// the brief: the cast member's own trait, else the first line of a written personality.
const temperament = computed(() => {
	const cast: unknown = content.value.cast
	if (isCastKey(cast)) return castTrait(cast)
	return (content.value.personality || '')
		.split(/(?<=\.)\s/)[0]
		.replace(/\.$/, '')
})
// A plan can carry a cast key without the name; the partner still needs one on screen.
const characterName = computed(() => {
	const cast: unknown = content.value.cast
	return (
		content.value.character ||
		(isCastKey(cast) ? CAST_NAMES[cast] : '') ||
		content.value.character_role ||
		__('them')
	)
})
const evidence = computed(() => props.activity.evidence)
const session = ref<string | null>(null)
const stage = ref<'brief' | 'chat' | 'result'>('brief')
const turns = ref(0)
const starting = ref(false)
const finishing = ref(false)

// The learner's replies. FlowChat leaves the hidden brief out of its count.
const MIN_REPLIES = 2
const exchanges = computed(() => Number(content.value.exchanges) || 4)
// The server sends the most replies: with points to cover, the conversation goes on until they
// are all covered, up to that many.
const outOfReplies = computed(() => turns.value >= exchanges.value)

// The points that count, ticked off by the character as the learner covers them. Finishing early
// is for a learner who has covered them all; a role-play without points keeps the old rule.
const points = computed<string[]>(() => content.value.criteria || [])
const covered = ref<number[]>([])
const allCovered = computed(
	() => points.value.length > 0 && covered.value.length >= points.value.length
)
const ended = computed(() => outOfReplies.value || allCovered.value)
const { call } = useFrappe()
const loadPoints = async () => {
	if (!session.value) return
	try {
		const { message } = await call.get<{ message: number[] }>(
			'lms.lms.ai.api.roleplay_points',
			{ session: session.value }
		)
		covered.value = message
	} catch {
		covered.value = []
	}
}
watch(session, () => {
	covered.value = []
	void loadPoints()
})
// The character records points as it replies and the page hears them live. A live event can
// be missed, so the points are read again once each reply settles.
const refreshPoints = useDebounceFn(loadPoints, 800)
const onMessages = (replies: string[]) => {
	turns.value = replies.filter(countsAsReply).length
	void refreshPoints()
}
const onPoints = (data: { session?: string; points?: number[] }) => {
	if (data?.session && data.session === session.value)
		covered.value = data.points || []
}
socket?.on('lms_roleplay_points', onPoints)
onBeforeUnmount(() => socket?.off('lms_roleplay_points', onPoints))
const showQuotes = ref(false)

const passMark = computed(() => props.activity.content?.pass_mark || 70)

/** The grader writes what went well first, then what to change. */
const feedbackParts = computed(() => {
	const sentences = (evidence.value?.feedback || '')
		.trim()
		.split(/(?<=[.!?])\s+/)
		.filter(Boolean)
	return { well: sentences[0] || '', next: sentences.slice(1).join(' ') }
})

/** Grades written before the grader dropped its own quotation marks still carry them. */
const plainQuote = (text: string) =>
	`"${text.trim().replace(/^["“]+|["”]+$/g, '')}"`

watch(stage, (value) => emit('stage', value), { immediate: true })

// The setting opens with where they are; it can go on to say who the learner is.
const sceneLine = computed(() => {
	const setting = (content.value.setting || '').trim()
	return setting.split(/(?<=[.!?])\s+/)[0] || ''
})
const youAre = computed(() => {
	const rest = (content.value.setting || '')
		.trim()
		.split(/(?<=[.!?])\s+/)
		.slice(1)
		.join(' ')
	const match = rest.match(/^You are (.+)$/i)
	return match ? match[1].charAt(0).toUpperCase() + match[1].slice(1) : ''
})

const sync = () => {
	const ev = evidence.value
	if (ev?.status === 'Graded' || ev?.status === 'Grading')
		stage.value = 'result'
	else if (ev?.flow_session) {
		session.value = ev.flow_session
		stage.value = 'chat'
	} else stage.value = 'brief'
}
watch(() => [props.lesson, evidence.value?.status], sync, {
	immediate: true,
})

// The character writes their opening line while the learner reads the brief.
const { canListen } = useVoice()
const opening = useOpening(
	() => props.lesson,
	() => (isCastKey(content.value.cast) ? content.value.cast : 'lumi'),
	() => canListen && preferredMode() === 'speak'
)
watch(stage, (value) => value === 'brief' && opening.prepare(), {
	immediate: true,
})

const start = async () => {
	starting.value = true
	try {
		await opening.ready()
		session.value = await lessonApi.startRoleplay(
			props.lesson,
			canListen ? preferredMode() || 'type' : 'unavailable'
		)
		turns.value = 0
		stage.value = 'chat'
	} catch (err) {
		toast.error(resourceErrorMessage(err))
	} finally {
		starting.value = false
	}
}

const restart = () => {
	session.value = null
	start()
}

const finish = async () => {
	finishing.value = true
	try {
		await lessonApi.finishRoleplay(props.lesson)
		stage.value = 'result'
		emit('refresh')
	} catch (err) {
		toast.error(resourceErrorMessage(err))
	} finally {
		finishing.value = false
	}
}

// The grade arrives from the flow server's callback, so wait for it here.
let timer: ReturnType<typeof setInterval> | null = null
watch(
	() => stage.value === 'result' && evidence.value?.status !== 'Graded',
	(waiting) => {
		if (waiting && !timer) timer = setInterval(() => emit('refresh'), 4000)
		if (!waiting && timer) {
			clearInterval(timer)
			timer = null
		}
	},
	{ immediate: true }
)

const onGraded = (data: { lesson: string }) => {
	if (data?.lesson === props.lesson) emit('refresh')
}
socket?.on('lms_lesson_graded', onGraded)
onBeforeUnmount(() => {
	socket?.off('lms_lesson_graded', onGraded)
	if (timer) clearInterval(timer)
})
</script>
