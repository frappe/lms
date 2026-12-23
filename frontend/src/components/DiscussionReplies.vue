<template>
	<div class="mt-6">
		<div v-if="!singleThread" class="flex items-center mb-5 md:hidden">
			<Button
				variant="outline"
				class="text-p-base-medium"
				:label="__('Back to topics')"
				@click="showTopics = true"
			>
				<template #icon>
					<span
						class="lucide-chevron-left size-5 text-ink-gray-7 rtl:rotate-180"
					/>
				</template>
			</Button>
			<span class="text-lg-semibold ms-2 text-ink-gray-9">
				{{ decodeEntities(topic.title) }}
			</span>
		</div>
		<div
			v-if="!singleThread"
			class="hidden md:block text-lg-semibold mb-5 text-ink-gray-9"
		>
			{{ decodeEntities(topic.title) }}
		</div>

		<div
			v-if="singleThread && replies && !replies.length"
			class="mb-5 flex items-start gap-3 rounded-5 bg-surface-gray-1 p-4"
		>
			<span
				class="lucide-message-circle size-5 shrink-0 text-ink-gray-5"
				aria-hidden="true"
			/>
			<div class="space-y-0.5">
				<div class="text-base-medium text-ink-gray-8">
					{{ __('Start the conversation') }}
				</div>
				<div class="text-p-sm text-ink-gray-6">
					{{
						__(
							'Ask a question or share something useful. Everyone in this batch can read and reply here.'
						)
					}}
				</div>
			</div>
		</div>

		<ul class="list-none">
			<li v-for="(reply, index) in replies" :key="reply.name">
				<div class="py-3" :class="{ 'border-b': index + 1 != replies.length }">
					<div class="flex items-center justify-between mb-2">
						<div class="flex items-center text-ink-gray-6">
							<UserAvatar :user="reply.user" class="me-2" />
							<span>
								{{ reply.user.full_name }}
							</span>
							<span class="text-sm ms-2">
								{{ timeAgo(reply.creation) }}
							</span>
						</div>
						<Dropdown
							v-if="reply.is_own && !reply.editable && !readOnlyMode"
							:options="[
								{
									label: __('Edit'),
									onClick() {
										reply.editable = true
									},
								},
								{
									label: __('Delete'),
									onClick() {
										deleteReply(reply)
									},
								},
							]"
						>
							<template #default>
								<Button variant="ghost" :label="__('Reply actions')">
									<template #icon>
										<span class="lucide-more-horizontal size-4" />
									</template>
								</Button>
							</template>
						</Dropdown>
						<div v-if="reply.editable">
							<Button variant="ghost" @click="postEdited(reply)">
								{{ __('Post') }}
							</Button>
							<Button variant="ghost" @click="reply.editable = false">
								{{ __('Discard') }}
							</Button>
						</div>
					</div>
					<RichTextEditor
						:ariaLabel="__('Reply by {0}').format(reply.user.full_name)"
						:content="reply.reply"
						@change="(val) => (reply.reply = val)"
						:editable="reply.editable || false"
						:fixedMenu="reply.editable || false"
						:variant="reply.editable ? 'outline' : 'ghost'"
						:editorClass="
							reply.editable
								? 'prose-table:table-fixed prose-td:p-2 prose-th:p-2 prose-td:border prose-th:border prose-td:border-outline-gray-2 prose-th:border-outline-gray-2 prose-td:relative prose-th:relative prose-th:bg-surface-gray-2 prose-sm'
								: 'prose-sm'
						"
					/>
				</div>
			</li>
		</ul>

		<RichTextEditor
			v-if="renderEditor && !readOnlyMode"
			:ariaLabel="__('Your reply')"
			:content="newReply"
			:mentions="mentionUsers"
			@change="(val) => (newReply = val)"
			:placeholder="__('Type your reply here...')"
			:fixedMenu="true"
			minHeight="7rem"
			editorClass="prose-table:table-fixed prose-td:p-2 prose-th:p-2 prose-td:border prose-th:border prose-td:border-outline-gray-2 prose-th:border-outline-gray-2 prose-td:relative prose-th:relative prose-th:bg-surface-gray-2 prose-sm"
		/>
		<div v-if="!readOnlyMode" class="flex justify-between mt-2">
			<span> </span>
			<Button :loading="posting" @click="postReply()">
				<span>
					{{ __('Post') }}
				</span>
			</Button>
		</div>
	</div>
</template>
<script setup>
import { Button, Dropdown, toast } from 'frappe-ui'
import { decodeEntities, timeAgo } from '@/utils'
import UserAvatar from '@/components/UserAvatar.vue'
import { computed, ref, inject, onMounted } from 'vue'
import { useTelemetry } from '@framework/ui/telemetry/index'
import RichTextEditor from '@/components/RichTextEditor.vue'

import {
	useFrappe,
	useFrappeDocumentEventListener,
	useFrappeGetCall,
	useFrappePostCall,
	useRealtimeEvent,
	useFrappeMutation,
} from '@/data'

const showTopics = defineModel('showTopics')
const newReply = ref('')
const user = inject('$user')
const { call } = useFrappe()
const mentionUsers = ref([])
const renderEditor = ref(false)
const readOnlyMode = window.read_only_mode
const { capture } = useTelemetry()

const props = defineProps({
	topic: {
		type: Object,
		required: true,
	},
	singleThread: {
		type: Boolean,
		default: false,
	},
	doctype: {
		type: String,
		required: true,
	},
	docname: {
		type: String,
		required: true,
	},
})

// The server pings the topic's room on every reply change; the payload is the topic only.
const onReplyChange = (data) => {
	if (data?.topic === props.topic.name) refreshReplies()
}

useRealtimeEvent('lms_discussion_reply', onReplyChange)
// Holds the topic's room, where the server sends lms_discussion_reply.
useFrappeDocumentEventListener(
	'LMS Discussion',
	() => props.topic.name,
	() => {},
	false
)

onMounted(() => {
	fetchMentionUsers()
})

const repliesCall = useFrappeGetCall(
	'lms.lms.discussions.threads.get_replies',
	() => ({ topic: props.topic.name })
)
const replies = computed(() => repliesCall.data.value?.message)
const emit = defineEmits(['changed'])
const refreshReplies = () => {
	repliesCall.mutate()
	emit('changed')
}

const fetchMentionUsers = () => {
	// Render the editor right away; the @ menu reads mentionUsers live, so it
	// fills in once the user list resolves.
	renderEditor.value = true
	if (!user.data?.can_review_assessments) return
	call
		.get('lms.lms.discussions.threads.get_mentionable_people', {
			doctype: props.doctype,
			docname: props.docname,
		})
		.then(({ message }) => {
			// The username is the stored id; the list and the mention show the name.
			mentionUsers.value = Object.values(message).map((user) => {
				return {
					value: user.username,
					label: user.full_name,
				}
			})
		})
}

const { call: sendReply, loading: posting } = useFrappePostCall(
	'lms.lms.discussions.threads.post_reply'
)

const replySend = useFrappeMutation({
	run: () => sendReply({ topic: props.topic.name, reply: newReply.value }),
	onSuccess() {
		newReply.value = ''
		refreshReplies()
		capture('discussion_reply_created')
	},
	onError(err) {
		toast.error(err.messages?.[0] || err)
		console.error(err)
	},
})

const postReply = () => {
	if (posting.value) return
	if (!newReply.value) {
		toast.error(__('Reply cannot be empty.'))
		return
	}
	replySend.run()
}

const postEdited = (reply) => {
	if (!reply.reply) {
		toast.error(__('Reply cannot be empty.'))
		return
	}
	call
		.post('lms.lms.discussions.threads.edit_reply', {
			name: reply.name,
			reply: reply.reply,
		})
		.then(() => {
			reply.editable = false
			refreshReplies()
		})
		.catch((err) => {
			toast.error(err.messages?.[0] || err)
			console.error(err)
		})
}

const deleteReply = (reply) => {
	call
		.post('lms.lms.discussions.threads.delete_reply', { name: reply.name })
		.then(() => {
			refreshReplies()
		})
		.catch((err) => {
			toast.error(err.messages?.[0] || err)
			console.error(err)
		})
}
</script>
