<template>
	<Dialog v-model:open="open" size="2xl">
		<template #title>
			<div class="flex items-center justify-between gap-3 pe-2">
				<div class="min-w-0">
					<h3 class="truncate text-xl-semibold text-ink-gray-9">
						{{ summary?.member_name || __('Learner') }}
					</h3>
					<div
						v-if="summary"
						class="mt-1 flex items-center gap-2 text-p-sm text-ink-gray-6"
					>
						<span class="truncate">{{ summary.course_title }}</span>
						<span aria-hidden="true">·</span>
						<Badge :theme="statusTheme">{{ statusLabel }}</Badge>
					</div>
				</div>
				<!-- Clears everything they did in the course; it asks first. -->
				<Button
					v-if="summary && summary.status !== 'Not Started'"
					:label="__('Reset progress')"
					@click="resetAll"
				>
					<template #prefix>
						<span class="lucide-rotate-ccw size-4" aria-hidden="true" />
					</template>
				</Button>
			</div>
		</template>
		<div>
			<div
				v-if="!summary"
				class="h-48 animate-pulse rounded-7 bg-surface-gray-1"
			/>
			<div v-else class="space-y-4">
				<div class="grid grid-cols-1 gap-2 sm:grid-cols-3">
					<div class="rounded-7 bg-surface-gray-1 px-4 py-3">
						<div class="text-p-sm text-ink-gray-6">{{ __('Done') }}</div>
						<div class="mt-1 text-lg-semibold text-ink-gray-9">
							{{ __('{0} of {1}').format(summary.done, summary.total) }}
						</div>
					</div>
					<div class="rounded-7 bg-surface-gray-1 px-4 py-3">
						<div class="text-p-sm text-ink-gray-6">{{ __('Score') }}</div>
						<div class="mt-1 text-lg-semibold text-ink-gray-9">
							{{
								summary.status === 'Not Started'
									? __('Not yet')
									: `${summary.score}%`
							}}
						</div>
						<div
							v-if="summary.passing_score"
							class="mt-0.5 text-p-sm text-ink-gray-6"
						>
							{{ __('Pass mark {0}%').format(summary.passing_score) }}
						</div>
					</div>
					<div class="rounded-7 bg-surface-gray-1 px-4 py-3">
						<div class="text-p-sm text-ink-gray-6">{{ __('Last active') }}</div>
						<div class="mt-1 text-lg-semibold text-ink-gray-9">
							{{
								summary.last_active ? timeAgo(summary.last_active) : __('Never')
							}}
						</div>
					</div>
				</div>

				<div
					v-if="summary.work_on"
					class="rounded-7 border border-outline-amber-2 bg-surface-amber-1 px-4 py-3"
				>
					<div class="text-p-sm text-ink-amber-7">{{ __('Work on') }}</div>
					<div class="mt-0.5 text-p-base text-ink-gray-9">
						{{ summary.work_on }}
					</div>
				</div>

				<div
					v-if="summary.require_sign_off && !summary.signed_off_by"
					class="flex items-center justify-between gap-3 rounded-7 bg-surface-gray-1 px-4 py-3"
				>
					<span class="text-p-base text-ink-gray-8">{{
						__('Checked it with them in person?')
					}}</span>
					<Button :loading="signingOff" @click="signOff">{{
						__('Sign off')
					}}</Button>
				</div>

				<ul class="divide-y divide-outline-gray-1">
					<li v-for="row in summary.lessons" :key="row.name" class="py-3">
						<div class="flex items-center gap-3">
							<span
								class="flex size-8 shrink-0 items-center justify-center rounded-6"
								:class="KINDS[row.kind]?.tile"
								aria-hidden="true"
							>
								<span :class="KINDS[row.kind]?.icon" class="size-4" />
							</span>
							<div class="min-w-0 flex-1">
								<div class="truncate text-p-base text-ink-gray-9">
									{{ row.title }}
								</div>
								<div class="truncate text-p-sm text-ink-gray-6">
									{{
										[KINDS[row.kind]?.label(), row.detail]
											.filter(Boolean)
											.join(' · ')
									}}
								</div>
							</div>
							<Badge :theme="badgeOf(row).theme">{{
								badgeOf(row).label
							}}</Badge>
							<!-- Fixed slots, so the badges line up whatever each row offers. -->
							<div class="flex shrink-0 items-center gap-1">
								<div class="flex w-7 justify-center">
									<Dropdown
										v-if="row.started || row.done"
										:options="[
											{
												label: __('Reset this lesson'),
												icon: 'lucide-rotate-ccw',
												onClick: () => resetLesson(row),
											},
										]"
										:button="{
											icon: 'lucide-ellipsis',
											variant: 'ghost',
											label: __('More options'),
										}"
									/>
								</div>
								<div class="flex w-7 justify-center">
									<Button
										v-if="row.feedback || row.transcript?.length"
										variant="ghost"
										:aria-label="__('Show details')"
										:aria-expanded="Boolean(expanded[row.name])"
										@click="expanded[row.name] = !expanded[row.name]"
									>
										<template #icon>
											<span
												class="size-4 text-ink-gray-6"
												:class="
													expanded[row.name]
														? 'lucide-chevron-up'
														: 'lucide-chevron-down'
												"
											/>
										</template>
									</Button>
								</div>
							</div>
						</div>
						<div v-if="expanded[row.name]" class="ms-11 mt-2 space-y-2">
							<p v-if="row.feedback" class="text-p-sm text-ink-gray-7">
								{{ row.feedback }}
							</p>
							<div
								v-if="row.transcript?.length"
								class="space-y-1.5 rounded-7 bg-surface-gray-1 p-3 text-p-sm"
							>
								<div v-for="(turn, i) in row.transcript" :key="i">
									<span class="text-ink-gray-6"
										>{{
											turn.speaker === 'Learner'
												? summary.member_name
												: __('Character')
										}}:</span
									>
									<span class="text-ink-gray-8"> {{ turn.text }}</span>
								</div>
							</div>
						</div>
					</li>
				</ul>
			</div>
		</div>
	</Dialog>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { Badge, Button, Dialog, dialog, Dropdown, toast } from 'frappe-ui'
import { useFrappe } from '@/data'
import { timeAgo } from '@/utils/format'
import { TUTOR_NAME } from '@/utils/characters'
import { resourceErrorMessage } from '@/utils/resource'

const { call } = useFrappe()

const props = defineProps<{ enrollment: string }>()
const emit = defineEmits<{ changed: [] }>()
const open = defineModel<boolean>('open', { default: false })

const summary = ref<Record<string, any> | null>(null)
const expanded = reactive<Record<string, boolean>>({})
const signingOff = ref(false)

const KINDS: Record<
	string,
	{ label: () => string; icon: string; tile: string }
> = {
	lumi: {
		label: () => __('Lesson with {0}').format(TUTOR_NAME),
		icon: 'lucide-book-open text-ink-blue-6',
		tile: 'bg-surface-blue-1',
	},
	roleplay: {
		label: () => __('Role-play'),
		icon: 'lucide-messages-square text-ink-amber-6',
		tile: 'bg-surface-amber-1',
	},
	scenario: {
		label: () => __('Scenario'),
		icon: 'lucide-signpost text-ink-violet-6',
		tile: 'bg-surface-violet-1',
	},
	quiz: {
		label: () => __('Check'),
		icon: 'lucide-circle-check text-ink-green-6',
		tile: 'bg-surface-green-1',
	},
}

const statusLabel = computed(() =>
	summary.value?.status === 'Passed'
		? __('Passed')
		: summary.value?.status === 'In Progress'
		? __('In progress')
		: __('Not started')
)
const statusTheme = computed(() =>
	summary.value?.status === 'Passed'
		? 'green'
		: summary.value?.status === 'In Progress'
		? 'amber'
		: 'gray'
)

const badgeOf = (row: Record<string, any>) => {
	if (row.grading) return { label: __('Grading'), theme: 'gray' }
	if (!row.done)
		return {
			label: row.started ? __('In progress') : __('Not started'),
			theme: row.started ? 'amber' : 'gray',
		}
	if (row.score === null || row.score === undefined)
		return { label: __('Done'), theme: 'green' }
	return { label: `${row.score}%`, theme: row.passed ? 'green' : 'red' }
}

const load = async () => {
	try {
		summary.value = (
			await call.post('lms.lms.ai.api.course_learner_summary', {
				enrollment: props.enrollment,
			})
		).message
	} catch (err) {
		toast.error(resourceErrorMessage(err))
	}
}

const signOff = async () => {
	signingOff.value = true
	try {
		await call.post('lms.lms.ai.api.sign_off_enrollment', {
			enrollment: props.enrollment,
		})
		await load()
		emit('changed')
	} catch (err) {
		toast.error(resourceErrorMessage(err))
	} finally {
		signingOff.value = false
	}
}

// Starting over clears every result they have in the course, so it asks first.
const resetAll = () =>
	dialog.confirm({
		title: __("Reset {0}'s progress?").format(summary.value?.member_name),
		message: __(
			'Their lessons, role-plays and score in this course are cleared. They can start again from the first lesson.'
		),
		actions: [
			{
				label: __('Reset'),
				theme: 'red',
				variant: 'solid',
				onClick: async ({ close }: { close: () => void }) => {
					try {
						await call.post('lms.lms.ai.api.reset_enrollment', {
							enrollment: props.enrollment,
						})
					} catch (err) {
						toast.error(resourceErrorMessage(err))
						return
					}
					close()
					await load()
					emit('changed')
				},
			},
		],
	})

// One lesson over: its result and progress go, the rest of the course stays.
const resetLesson = (row: Record<string, any>) =>
	dialog.confirm({
		title: __('Reset {0}?').format(row.title),
		message: __(
			'Their result in this lesson is cleared, and they take it again. Their other lessons stay as they are.'
		),
		actions: [
			{
				label: __('Reset'),
				theme: 'red',
				variant: 'solid',
				onClick: async ({ close }: { close: () => void }) => {
					try {
						await call.post('lms.lms.ai.api.reset_enrollment_lesson', {
							enrollment: props.enrollment,
							lesson: row.name,
						})
					} catch (err) {
						toast.error(resourceErrorMessage(err))
						return
					}
					close()
					await load()
					emit('changed')
				},
			},
		],
	})

onMounted(load)
</script>
