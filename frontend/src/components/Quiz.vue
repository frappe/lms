<template>
	<AssessmentCard
		v-if="quiz.loading && !quiz.data"
		aria-busy="true"
		data-testid="quiz-skeleton"
	>
		<AssessmentCardHeader icon="lucide-circle-help" :title="__('Quiz')" />
		<div class="space-y-4 p-3.5">
			<Skeleton class="h-5 w-1/3 rounded-4" />
			<div class="grid grid-cols-2 gap-2 @lg:grid-cols-4">
				<Skeleton v-for="i in 4" :key="i" class="h-14 rounded-6" />
			</div>
			<div class="flex justify-end">
				<Skeleton class="h-8 w-24 rounded-4" />
			</div>
		</div>
	</AssessmentCard>
	<div
		v-else-if="quiz.data"
		ref="quizContainer"
		data-testid="quiz-fullscreen-container"
		class="quiz-container space-y-4 bg-surface-base"
		:class="{
			'fullscreen-quiz min-h-screen overflow-y-auto w-full p-4 md:py-8':
				isFullscreenActive,
		}"
	>
		<div
			:inert="isFullscreenLocked"
			:aria-hidden="isFullscreenLocked || undefined"
			data-testid="quiz-content-wrapper"
			class="space-y-4"
		>
			<AssessmentCard>
				<AssessmentCardHeader
					v-if="activeQuestion > 0 || quizSubmission.data"
					icon="lucide-circle-help"
					:title="__('Quiz')"
					:subtitle="
						activeQuestion > 0 && !quizSubmission.data
							? quizSubtitle
							: undefined
					"
				>
					<Badge
						v-if="proctoringRunning"
						data-testid="violation-count"
						size="sm"
						:theme="violationCount > 0 ? 'red' : 'green'"
					>
						<template #prefix>
							<span class="lucide-camera size-3" aria-hidden="true" />
						</template>
						{{
							__('{0} / {1} violations').format(
								violationCount,
								quiz.data.max_violations
							)
						}}
					</Badge>
					<!-- After a submit the result says it beside Try again. -->
					<span
						v-if="
							!preview &&
							attemptsReady &&
							attemptsLeft !== null &&
							!quizSubmission.data &&
							!scheduleBlocked
						"
						class="hidden text-xs text-ink-gray-6 sm:inline"
					>
						{{ attemptsLeftLabel(attemptsLeft) }}
					</span>
					<Badge
						v-if="
							activeQuestion > 0 && !quizSubmission.data && quiz.data.duration
						"
						data-testid="quiz-timer"
						size="sm"
						:theme="timerTheme"
					>
						<template #prefix>
							<span class="lucide-timer size-3" />
						</template>
						{{ formatTimer(timer) }}
					</Badge>
				</AssessmentCardHeader>

				<!-- The monitor runs detection and floats its camera over the page, so it
			     needs no room here; zero height, not display:none, so its first
			     video still plays while it starts. The count sits in the header. -->
				<div v-if="proctoringRunning" class="h-0 overflow-hidden">
					<ProctoringMonitor
						:active="proctoringActive"
						@violation="handleViolation"
						@warning="handleWarning"
						@camera-ready="() => {}"
						@camera-denied="() => {}"
					/>
				</div>

				<div v-if="activeQuestion == 0">
					<!-- What the quiz is comes first, then the rules for taking it. -->
					<!-- Before it opens and after it closes the quiz can't be taken, so its
				     numbers and rules stay hidden and the notice says when. -->
					<div
						class="space-y-4 px-5 pb-4 pt-5 @lg:px-6 @lg:pt-6"
						:class="{
							'border-b border-outline-gray-1': !scheduleBlocked || inVideo,
						}"
					>
						<!-- One card: what it is, then what taking it involves. -->
						<div data-quiz-heading class="flex items-center gap-4">
							<span
								class="flex size-11 shrink-0 items-center justify-center rounded-7 bg-surface-gray-2"
								aria-hidden="true"
							>
								<span class="lucide-circle-help size-5 text-ink-gray-7" />
							</span>
							<div class="min-w-0">
								<div class="text-p-sm text-ink-gray-6">{{ __('Quiz') }}</div>
								<div class="text-xl-semibold text-ink-gray-9">
									{{ quiz.data.title }}
								</div>
							</div>
						</div>
						<QuizStats
							v-if="!scheduleBlocked"
							:questions="questions.length"
							:duration="quiz.data.duration"
							:passingPercentage="quiz.data.passing_percentage"
							:attemptsLeft="preview ? null : attemptsLeft"
							:maxAttempts="preview ? quiz.data.max_attempts : null"
							:attemptsLoading="!attemptsReady"
						/>
						<Alert
							v-if="scheduleNotice"
							data-testid="quiz-schedule-notice"
							:data-state="scheduleNotice.state"
							:theme="scheduleNotice.theme"
							:icon="SCHEDULE_ICONS[scheduleNotice.state]"
							:title="scheduleNotice.title"
							:description="scheduleNotice.description"
						/>
					</div>

					<div
						v-if="
							introTips.length &&
							questions.length &&
							!attemptsExhausted &&
							!scheduleBlocked
						"
						class="space-y-2.5 px-5 pt-4 @lg:px-6"
					>
						<div class="text-base-semibold text-ink-gray-9">
							{{ __('Before you start') }}
						</div>
						<ul class="space-y-1.5">
							<li
								v-for="(tip, index) in introTips"
								:key="index"
								class="flex items-start gap-x-3 text-p-base text-ink-gray-7"
							>
								<span
									:class="tip.icon"
									class="mt-0.5 size-4 shrink-0 text-ink-gray-5"
									aria-hidden="true"
								/>
								<span>{{ tip.text }}</span>
							</li>
						</ul>
					</div>

					<div
						v-if="!scheduleBlocked"
						class="space-y-3 px-5 pb-5 pt-4 @lg:px-6 @lg:pb-6"
					>
						<template v-if="!questions.length">
							<p class="text-p-base text-ink-gray-6">
								{{ __('This quiz has no questions available yet.') }}
							</p>
						</template>
						<template v-else-if="attemptsUnknown">
							<p class="text-p-base text-ink-gray-6">
								{{
									__(
										"Your past attempts didn't load. Try again to start the quiz."
									)
								}}
							</p>
							<div class="flex items-center gap-2">
								<Button :loading="attempts.loading" @click="attempts.reload()">
									{{ __('Try again') }}
								</Button>
							</div>
						</template>
						<template v-else-if="attemptsExhausted">
							<FeedbackBanner :correct="false">
								{{
									__(
										"You've used all {0} {1} for this quiz. Reach out to your instructor if you need to try again."
									).format(
										quiz.data.max_attempts,
										quiz.data.max_attempts == 1 ? __('attempt') : __('attempts')
									)
								}}
							</FeedbackBanner>
						</template>
						<div
							v-if="
								quiz.data.enable_proctoring &&
								attemptsReady &&
								!attemptsExhausted &&
								!scheduleBlocked
							"
							class="-mx-3.5 -mt-3.5 grid border-b border-outline-gray-1 @2xl:grid-cols-2 @2xl:divide-x @2xl:divide-outline-gray-1 rtl:divide-x-reverse"
						>
							<!-- One band split by a divider, not two boxed cards: the quiz card
						     is the only box. It is the first thing in this section whenever it
						     shows, hence the negative top margin against the rules above. -->
							<div
								class="flex flex-col gap-3 border-b border-outline-gray-1 p-3.5 md:border-b-0"
							>
								<div class="text-sm-semibold text-ink-gray-8">
									{{ __('Camera Setup') }}
								</div>
								<div class="flex min-h-[18rem] flex-1 flex-col md:min-h-0">
									<ProctoringMonitor
										class="flex min-h-0 flex-1 flex-col"
										:active="false"
										@camera-ready="cameraReady = true"
										@camera-lost="cameraReady = false"
										@camera-denied="() => {}"
										@violation="handleViolation"
										@warning="handleWarning"
									/>
								</div>
							</div>

							<div class="flex flex-col gap-1 p-3.5">
								<div class="text-sm-semibold text-ink-gray-8">
									{{ __('Proctoring Rules') }}
								</div>
								<div class="divide-y divide-outline-gray-1">
									<div
										v-for="rule in proctoringRules"
										:key="rule.icon"
										class="flex items-start gap-3 py-2.5"
									>
										<span
											:class="rule.icon"
											class="mt-0.5 size-4 shrink-0 text-ink-gray-5"
										/>
										<div>
											<div class="text-sm text-ink-gray-8">
												{{ rule.title }}
											</div>
											<div class="mt-0.5 text-p-sm text-ink-gray-6">
												{{ rule.hint }}
											</div>
										</div>
									</div>
									<div class="flex items-start gap-3 py-2.5">
										<span
											class="lucide-alert-triangle mt-0.5 size-4 shrink-0 text-ink-orange-4"
										/>
										<div class="text-p-sm text-ink-orange-5">
											{{
												__(
													'After {0} {1}, the quiz will be automatically submitted.'
												).format(
													quiz.data.max_violations,
													quiz.data.max_violations == 1
														? __('violation')
														: __('violations')
												)
											}}
										</div>
									</div>
								</div>
							</div>
						</div>

						<!-- Alert for non-proctored full-screen enforced quizzes -->
						<Alert
							v-if="
								isFullscreenEnforced &&
								!isDeviceFullscreenSupported &&
								attemptsReady &&
								!attemptsExhausted &&
								!scheduleBlocked
							"
							theme="red"
							data-testid="fullscreen-unsupported-alert"
							:title="__('Full-screen mode not supported')"
							:description="
								__(
									'This quiz requires full-screen mode, which is not supported on this device or browser. Please use a supported browser to take this quiz.'
								)
							"
							class="mb-4"
						/>
						<Alert
							v-else-if="
								isFullscreenEnforced &&
								fullscreenEntryFailed &&
								attemptsReady &&
								!attemptsExhausted &&
								!scheduleBlocked
							"
							theme="red"
							data-testid="fullscreen-entry-error-alert"
							:title="__('Could not enter full-screen mode')"
							:description="
								__(
									'Full-screen mode is required to start this quiz. Please allow full-screen mode and try again.'
								)
							"
							class="mb-4"
						/>
						<Alert
							v-else-if="
								!quiz.data.enable_proctoring &&
								isFullscreenEnforced &&
								attemptsReady &&
								!attemptsExhausted &&
								!scheduleBlocked
							"
							theme="blue"
							:title="__('Full-screen required')"
							:description="
								__(
									'This quiz requires full-screen mode. Starting the quiz will enter full-screen mode.'
								)
							"
							class="mb-4"
						/>

						<!-- Last, after the camera and the rules: the learner reads them and sees the
					     camera turn ready on the way to the button it unlocks. -->
						<div
							v-if="
								questions.length &&
								attemptsReady &&
								!attemptsExhausted &&
								!scheduleBlocked
							"
							class="flex flex-wrap items-center justify-between gap-3"
						>
							<span class="text-sm text-ink-gray-6">
								<template v-if="quiz.data.enable_proctoring && !cameraReady">
									{{
										__(
											'Position your face in the camera to enable the start button.'
										)
									}}
								</template>
							</span>
							<div class="flex items-center gap-2">
								<!-- A personal retake reloads for its new questions; it starts once they are in. -->
								<Button
									variant="solid"
									:loading="quiz.loading || attemptLoading"
									:disabled="
										quiz.loading ||
										(!!quiz.data.enable_proctoring && !cameraReady) ||
										(isFullscreenEnforced && !isDeviceFullscreenSupported)
									"
									@click="startQuiz"
								>
									{{ __('Start Quiz') }}
								</Button>
							</div>
						</div>
					</div>
				</div>

				<div v-else-if="!quizSubmission.data">
					<template v-for="(question, qtidx) in questions" :key="question.name">
						<div v-if="qtidx == activeQuestion - 1 && questionDetails.data">
							<div
								class="flex h-12 items-center gap-3 border-b border-outline-gray-1 bg-surface-gray-1 px-4 sm:px-6"
							>
								<span class="shrink-0 text-sm text-ink-gray-6">
									{{
										__('Question {0} of {1}').format(
											activeQuestion,
											questions.length
										)
									}}
								</span>
								<div
									role="progressbar"
									class="w-40 min-w-0 [&>div>div]:bg-surface-gray-4"
									:aria-label="__('Quiz progress')"
									aria-valuemin="0"
									:aria-valuemax="questions.length"
									:aria-valuenow="activeQuestion"
									:aria-valuetext="
										__('Question {0} of {1}').format(
											activeQuestion,
											questions.length
										)
									"
								>
									<Progress
										size="md"
										aria-hidden="true"
										:value="(activeQuestion / questions.length) * 100"
									/>
								</div>
								<span class="ms-auto shrink-0 text-sm text-ink-gray-6">
									{{
										question.marks == 1
											? __('1 mark')
											: __('{0} marks').format(question.marks)
									}}
								</span>
							</div>

							<div class="space-y-5 p-4 sm:p-6">
								<div class="space-y-1.5">
									<div class="text-sm text-ink-gray-6">
										{{
											questionDetails.data.type == 'Open Ended'
												? __('Written response')
												: getInstructions(questionDetails.data)
										}}
									</div>
									<div
										:id="questionTextId"
										class="text-p-lg font-semibold text-ink-gray-9 break-words [&_img]:h-auto [&_img]:max-w-full"
										v-safe-html:rich="questionDetails.data.question"
									></div>
								</div>

								<div
									v-if="questionDetails.data.type == 'Choices'"
									:role="questionDetails.data.multiple ? 'group' : 'radiogroup'"
									:aria-labelledby="questionTextId"
									class="flex flex-col gap-1.5"
								>
									<template v-for="index in MAX_OPTIONS" :key="index">
										<template v-if="questionDetails.data[`option_${index}`]">
											<OptionRow
												:letter="optionLetter(index)"
												:state="optionState(index)"
												:tag="optionTag(index)"
											>
												<template #control>
													<input
														:type="
															questionDetails.data.multiple
																? 'checkbox'
																: 'radio'
														"
														:name="`${optionGroup}-${activeQuestion}`"
														class="absolute size-px opacity-0"
														:disabled="
															!!showAnswers.length ||
															(!!quiz.data.show_answers &&
																answeredEarlier.includes(currentQuestion))
														"
														:checked="!!selectedOptions[index - 1]"
														@change="markAnswer(index)"
													/>
													<span v-if="optionVerdict(index)" class="sr-only">{{
														optionVerdict(index)
													}}</span>
												</template>
												<span
													v-safe-html:rich="
														questionDetails.data[`option_${index}`]
													"
												></span>
												<template
													v-if="
														showAnswers.length &&
														showAnswers[index - 1] !== undefined &&
														questionDetails.data[`explanation_${index}`]
													"
													#explanation
												>
													{{ questionDetails.data[`explanation_${index}`] }}
												</template>
											</OptionRow>
										</template>
									</template>
									<div role="status" class="sr-only">
										<span
											v-if="showAnswers.length && quiz.data.show_answers"
											data-testid="quiz-feedback"
											>{{
												choiceCorrect ? __('Correct') : __('Incorrect')
											}}</span
										>
									</div>
								</div>
								<div
									v-else-if="questionDetails.data.type == 'User Input'"
									class="space-y-3"
								>
									<FormControl
										v-model="possibleAnswer"
										type="textarea"
										:aria-labelledby="questionTextId"
										:disabled="showAnswers.length ? true : false"
									/>
									<div role="status" class="empty:absolute">
										<FeedbackBanner
											v-if="showAnswers.length"
											data-testid="quiz-feedback"
											:correct="!!showAnswers[0]"
										>
											{{ showAnswers[0] ? __('Correct') : __('Incorrect') }}
										</FeedbackBanner>
									</div>
								</div>
								<div v-else>
									<RichTextEditor
										:content="possibleAnswer"
										@change="(val) => (possibleAnswer = val)"
										:editable="true"
										:fixedMenu="true"
										minHeight="7rem"
										:ariaLabelledby="questionTextId"
									/>
								</div>

								<div class="flex flex-wrap items-center gap-4 pt-2">
									<div class="flex-1">
										<Checkbox
											v-if="!quiz.data.show_answers"
											:label="__('Mark for review')"
											:model-value="reviewQuestions.includes(activeQuestion)"
											@update:model-value="
												(checked) => markForReview(!!checked, activeQuestion)
											"
										/>
										<span
											v-else-if="questionDetails.data.type == 'Open Ended'"
											class="text-sm text-ink-gray-6"
										>
											{{ __('Marked by your instructor') }}
										</span>
									</div>
									<div class="flex flex-1 justify-end gap-2">
										<Button
											v-if="!quiz.data.show_answers && activeQuestion > 1"
											@click="switchQuestion(activeQuestion - 1)"
										>
											<span>{{ __('Previous') }}</span>
										</Button>
										<Button
											v-if="
												quiz.data.show_answers &&
												!showAnswers.length &&
												!answeredEarlier.includes(currentQuestion) &&
												questionDetails.data.type != 'Open Ended'
											"
											variant="solid"
											:loading="answerCheckLoading"
											@click="checkAnswer()"
										>
											<span>{{ __('Check') }}</span>
										</Button>
										<Button
											v-else-if="activeQuestion != questions.length"
											:variant="quiz.data.show_answers ? 'solid' : 'subtle'"
											@click="
												quiz.data.show_answers
													? nextQuestion()
													: switchQuestion(activeQuestion + 1)
											"
										>
											<span>{{ __('Next') }}</span>
										</Button>
										<Button
											v-else-if="!preview"
											variant="solid"
											:loading="isSubmitting"
											:disabled="isSubmitting"
											@click="handleSubmitClick()"
										>
											<span>{{ __('Submit') }}</span>
										</Button>
									</div>
								</div>
							</div>
						</div>
					</template>
				</div>

				<div v-else>
					<div class="space-y-5 p-4 sm:p-6">
						<h2 ref="summaryHeading" tabindex="-1" class="sr-only">
							{{ __('Quiz result') }}
						</h2>
						<p
							v-if="quizSubmission.data.is_open_ended"
							class="text-p-base text-ink-gray-7"
						>
							{{
								__(
									"Your submission has been successfully saved. The instructor will review and grade it shortly, and you'll be notified of your final result."
								)
							}}
						</p>
						<template v-else>
							<div class="flex flex-wrap items-center gap-x-7 gap-y-4">
								<div class="relative size-28 shrink-0" :class="resultTone">
									<svg
										viewBox="0 0 36 36"
										class="size-28 -rotate-90"
										aria-hidden="true"
									>
										<circle
											cx="18"
											cy="18"
											r="16.5"
											fill="none"
											stroke-width="1"
											class="stroke-[color:var(--outline-gray-2)]"
										/>
										<circle
											v-if="resultPercent > 0"
											cx="18"
											cy="18"
											r="16.5"
											fill="none"
											stroke-width="1"
											stroke-linecap="round"
											stroke="currentColor"
											pathLength="100"
											:stroke-dasharray="`${resultPercent} 100`"
										/>
									</svg>
									<span class="sr-only">{{
										__('{0} of {1} marks').format(
											quizSubmission.data.score,
											quizSubmission.data.score_out_of
										)
									}}</span>
									<div
										class="absolute inset-0 flex flex-col items-center justify-center tabular-nums"
										aria-hidden="true"
									>
										<span class="text-2xl font-semibold text-ink-gray-9">{{
											quizSubmission.data.score
										}}</span>
										<span class="text-xs text-ink-gray-6">{{
											__('of {0} marks').format(
												quizSubmission.data.score_out_of
											)
										}}</span>
									</div>
								</div>
								<div class="min-w-0 flex-1 space-y-3">
									<p
										data-testid="quiz-verdict"
										class="text-xl font-semibold text-ink-gray-9"
									>
										{{ verdict }}
									</p>
									<div class="max-w-sm space-y-2">
										<div
											class="relative h-1 rounded-full bg-surface-gray-2"
											role="img"
											:aria-label="
												passMark
													? __(
															'You scored {0}%. The pass mark is {1}%.'
													  ).format(resultPercent, passMark)
													: __('You scored {0}%.').format(resultPercent)
											"
										>
											<div
												class="absolute inset-y-0 start-0 rounded-full bg-current"
												:class="resultTone"
												:style="{ width: `${resultPercent}%` }"
											/>
											<div
												v-if="passMark"
												class="absolute -top-1 h-3 w-0.5 rounded-full bg-surface-gray-7"
												:style="{ insetInlineStart: `${passMark}%` }"
												aria-hidden="true"
											/>
										</div>
										<div
											class="flex flex-wrap justify-between gap-x-4 text-sm tabular-nums"
											aria-hidden="true"
										>
											<span class="font-semibold text-ink-gray-9">{{
												__('You scored {0}%').format(resultPercent)
											}}</span>
											<span v-if="passMark" class="text-ink-gray-6">{{
												__('Pass mark {0}%').format(passMark)
											}}</span>
										</div>
									</div>
									<div
										v-if="canRetake || inVideo || retakeNote"
										class="flex flex-wrap items-center gap-3 pt-1"
									>
										<Button v-if="inVideo" @click="props.backToVideo()">
											{{ __('Resume Video') }}
										</Button>
										<Button
											v-if="canRetake"
											:variant="passed ? 'ghost' : 'solid'"
											:class="passed ? '-ms-2' : ''"
											@click="resetQuiz()"
										>
											{{ __('Try again') }}
										</Button>
										<span v-if="retakeNote" class="text-sm text-ink-gray-6">{{
											retakeNote
										}}</span>
									</div>
								</div>
							</div>
							<div
								v-if="answerCounts.length"
								class="border-t border-outline-gray-1 pt-2"
							>
								<component
									:is="answerList.length ? 'button' : 'div'"
									:type="answerList.length ? 'button' : undefined"
									class="flex w-full items-center gap-2.5 rounded-6 py-2 text-start"
									:aria-expanded="answerList.length ? answersOpen : undefined"
									@click="answersOpen = !answersOpen"
								>
									<span
										v-if="answerList.length"
										class="lucide-chevron-right size-4 shrink-0 text-ink-gray-6 transition-transform"
										:class="answersOpen ? 'rotate-90' : 'rtl:rotate-180'"
										aria-hidden="true"
									/>
									<span class="text-base font-semibold text-ink-gray-9">{{
										__('Your answers')
									}}</span>
									<span
										data-testid="answer-counts"
										class="ms-auto text-sm tabular-nums text-ink-gray-6"
										>{{
											answerCounts.map((count) => count.label).join(', ')
										}}</span
									>
								</component>
								<ol v-if="answersOpen && answerList.length">
									<li
										v-for="(answer, i) in answerList"
										:key="i"
										class="flex items-center gap-3.5 border-t border-outline-gray-1 py-3"
									>
										<span
											class="w-6 shrink-0 text-sm tabular-nums text-ink-gray-6"
											>{{ i + 1 }}</span
										>
										<span
											class="min-w-0 flex-1 break-words text-p-base text-ink-gray-9"
											>{{ answer.question }}</span
										>
										<span
											class="flex w-20 shrink-0 items-center justify-end gap-1.5 text-sm font-medium sm:w-28"
											:class="answerTone(answer)"
										>
											<span
												v-if="answer.correct === true"
												class="lucide-check size-4"
												aria-hidden="true"
											/>
											<span
												v-else-if="answer.correct === false"
												class="lucide-x size-4"
												aria-hidden="true"
											/>
											{{ answerLabel(answer) }}
										</span>
									</li>
								</ol>
							</div>
						</template>
						<p v-if="endedNote" class="text-p-base text-ink-gray-7">
							{{ endedNote }}
						</p>
						<div
							v-if="
								quizSubmission.data.is_open_ended &&
								(retakeNote || canRetake || inVideo)
							"
							class="flex flex-wrap items-center justify-between gap-3"
						>
							<span class="text-sm text-ink-gray-6">{{ retakeNote }}</span>
							<div class="flex items-center gap-2">
								<Button v-if="inVideo" @click="props.backToVideo()">
									{{ __('Resume Video') }}
								</Button>
								<Button
									v-if="canRetake"
									:variant="passed ? 'subtle' : 'solid'"
									@click="resetQuiz()"
								>
									{{ __('Try again') }}
								</Button>
							</div>
						</div>
					</div>
					<div
						v-if="quiz.data.enable_proctoring && summaryLog.length"
						class="border-t border-outline-gray-1 p-3.5"
					>
						<QuizActivityLog :entries="summaryLog" />
					</div>
					<div
						v-if="isEmbeddedInLesson && lessonNav.offered"
						class="flex items-center border-t border-outline-gray-1 px-4 py-3 sm:px-6"
						data-testid="quiz-lesson-nav"
					>
						<LessonNavButtons
							:hasPrev="lessonNav.hasPrev"
							:hasNext="lessonNav.hasNext"
							:nextLocked="lessonNav.nextLocked"
							:courseName="lessonNav.courseName"
							:courseQuery="lessonNav.courseQuery"
							routeless
							@switch="lessonNav.go"
							@course="lessonNav.toCourse"
						/>
					</div>
				</div>
			</AssessmentCard>

			<div
				v-if="
					activeQuestion > 0 &&
					!quizSubmission.data &&
					quiz.data.enable_proctoring &&
					summaryLog.length
				"
				class="rounded-6 border border-outline-gray-2 p-3.5"
			>
				<QuizActivityLog :entries="summaryLog" />
			</div>

			<div
				v-if="
					activeQuestion > 0 && !quizSubmission.data && !quiz.data.show_answers
				"
				class="rounded-6 border border-outline-gray-2 p-3.5"
			>
				<div class="text-sm-semibold text-ink-gray-9">
					{{ __('Questions') }}
				</div>
				<nav
					:aria-label="__('Question navigation')"
					class="mt-2 flex flex-wrap items-center gap-2"
				>
					<button
						v-for="index in questions.length"
						:key="index"
						type="button"
						:aria-label="
							(attemptedQuestions.includes(index)
								? __('Question {0}, answered')
								: __('Question {0}, not answered')
							).format(index)
						"
						:aria-current="activeQuestion == index ? 'step' : undefined"
						@click="switchQuestion(index)"
						class="relative flex h-6 w-6 cursor-pointer items-center justify-center rounded-full text-sm"
						:class="{
							'bg-surface-gray-7 text-ink-base font-medium':
								activeQuestion == index,
							'bg-surface-blue-2 text-ink-blue-5':
								activeQuestion != index && attemptedQuestions.includes(index),
							'bg-surface-gray-3':
								activeQuestion != index && !attemptedQuestions.includes(index),
						}"
					>
						{{ index }}
						<CircleCheck
							v-if="attemptedQuestions.includes(index)"
							class="absolute -top-1.5 -end-1.5 size-4 stroke-1.5 shrink-0 rounded-full bg-surface-base text-ink-green-8 fill-none"
							aria-hidden="true"
						/>
					</button>
				</nav>
			</div>

			<div
				v-if="
					activeQuestion > 0 && !quizSubmission.data && reviewQuestions.length
				"
				class="rounded-6 border border-outline-gray-2 p-3.5"
			>
				<div class="text-sm-semibold text-ink-gray-9">
					{{ __('Questions marked for review') }}
				</div>
				<div class="mt-2 flex flex-wrap items-center gap-2">
					<button
						v-for="index in reviewQuestions"
						:key="index"
						type="button"
						@click="switchQuestion(index)"
						class="flex h-6 w-6 cursor-pointer items-center justify-center rounded-full bg-surface-gray-3 text-sm"
					>
						{{ index }}
					</button>
				</div>
			</div>

			<div
				v-if="
					quiz.data.show_submission_history &&
					attempts?.data &&
					attempts.data.length > 0
				"
				class="mt-10"
			>
				<ResponsiveListView
					:columns="getSubmissionColumns()"
					:rows="attempts.data ?? []"
					row-key="name"
					title-key="creation"
					:options="getSubmissionOptions()"
				/>
			</div>
		</div>

		<!-- Full-screen requirement modal -->
		<Teleport :to="fullscreenTeleportTarget">
			<div
				v-if="isFullscreenLocked"
				data-testid="fullscreen-warning-modal"
				class="fixed inset-0 z-[100] flex items-center justify-center bg-black-overlay-700 backdrop-blur-sm p-4 text-center"
				role="dialog"
				aria-modal="true"
				aria-labelledby="quiz-fullscreen-title"
			>
				<div
					class="w-full max-w-md rounded-7 border border-outline-gray-2 bg-surface-base p-6 text-ink-gray-9 shadow-2xl"
				>
					<div
						class="mx-auto mb-4 flex size-12 items-center justify-center rounded-full bg-surface-red-2 text-ink-red-5"
					>
						<span class="lucide-maximize size-6" />
					</div>
					<h3
						id="quiz-fullscreen-title"
						class="text-lg font-semibold text-ink-gray-9"
					>
						{{ __('Full-screen mode required') }}
					</h3>
					<p class="mt-2 text-sm text-ink-gray-6">
						{{
							quiz.data?.enable_proctoring
								? __(
										'This exam has to stay in full-screen. Return to full screen to continue.'
								  )
								: __(
										'This quiz requires full-screen mode. Return to full screen to continue.'
								  )
						}}
					</p>
					<div class="mt-6 flex flex-col gap-2.5">
						<Button
							ref="fullscreenReturnButton"
							variant="solid"
							theme="red"
							size="md"
							class="w-full justify-center"
							@click="goFullScreen"
						>
							{{ __('Return to full screen') }}
						</Button>
						<Button
							variant="subtle"
							size="md"
							class="w-full justify-center"
							@click="showFullscreenLeaveConfirmation = true"
						>
							{{ __('Submit and leave') }}
						</Button>
					</div>
				</div>
			</div>
		</Teleport>
	</div>
	<EmptyStateLayout
		v-else-if="quiz.error"
		data-testid="quiz-unavailable"
		name="quiz"
		:icon="noQuizAccess ? 'lucide-lock' : 'lucide-circle-alert'"
		width="lg"
		:title="quizErrorTitle"
		:description="
			noQuizAccess
				? __(
						'Only students in a course or batch that uses this quiz can take it. Ask your instructor to add you.'
				  )
				: __('Check your connection and try again.')
		"
	>
		<Button v-if="!noQuizAccess" :loading="quiz.loading" @click="quiz.reload()">
			{{ __('Try again') }}
		</Button>
	</EmptyStateLayout>
	<Dialog
		v-model:open="showFullscreenLeaveConfirmation"
		:title="__('Submit and leave quiz?')"
		:actions="[
			{
				size: 'sm',
				label: __('Submit and leave'),
				variant: 'solid',
				theme: 'red',
				onClick() {
					confirmFullscreenExitLeave()
				},
			},
		]"
	>
		<template #default>
			<p class="text-base text-ink-gray-6 leading-5">
				{{
					__(
						'Your current answers will be submitted and this attempt will end. You cannot undo this.'
					)
				}}
			</p>
		</template>
	</Dialog>
	<Dialog
		v-model:open="showSubmissionConfirmation"
		:title="__('Are you sure you want to submit the quiz?')"
		:actions="[
			{
				size: 'sm',
				label: __('Submit'),
				variant: 'solid',
				onClick() {
					submitQuiz()
					showSubmissionConfirmation = false
				},
			},
		]"
	>
		<template #default>
			<div class="space-y-3">
				<p
					v-if="questions.length - attemptedQuestions.length > 0"
					class="text-base text-ink-gray-6 leading-5"
				>
					{{
						__(
							'You have {0} unattempted {1}. They will be marked incorrect if you submit.'
						).format(
							questions.length - attemptedQuestions.length,
							questions.length - attemptedQuestions.length == 1
								? __('question')
								: __('questions')
						)
					}}
				</p>
				<p v-else class="text-base text-ink-gray-6 leading-5">
					{{ __('All questions have been attempted.') }}
				</p>
				<div class="space-y-1.5">
					<div
						class="flex h-2.5 rounded-full overflow-hidden bg-surface-gray-3"
					>
						<div
							class="h-full rounded-full transition-all"
							:class="
								attemptedQuestions.length === questions.length
									? 'bg-surface-green-7'
									: 'bg-surface-green-7'
							"
							:style="{
								width:
									(attemptedQuestions.length / questions.length) * 100 + '%',
							}"
						/>
					</div>
					<div class="flex justify-between text-xs">
						<span class="text-ink-green-6 font-medium">{{
							__('{0} attempted').format(attemptedQuestions.length)
						}}</span>
						<span
							:class="
								questions.length - attemptedQuestions.length > 0
									? 'text-ink-orange-6 font-medium'
									: 'text-ink-gray-6'
							"
						>
							{{
								__('{0} unattempted').format(
									questions.length - attemptedQuestions.length
								)
							}}
						</span>
					</div>
				</div>
			</div>
		</template>
	</Dialog>
	<Dialog
		v-model:open="showLeaveConfirmation"
		:title="__('Leave the quiz?')"
		:actions="[
			{
				size: 'sm',
				label: __('Leave and submit'),
				variant: 'solid',
				theme: 'red',
				onClick() {
					answerLeave(true)
				},
			},
			{
				size: 'sm',
				label: __('Stay'),
				onClick() {
					answerLeave(false)
				},
			},
		]"
	>
		<template #default>
			<p class="text-base leading-5 text-ink-gray-6">
				{{
					__(
						'This is a proctored quiz. Leaving this page submits it now with the answers you have given so far.'
					)
				}}
			</p>
		</template>
	</Dialog>
</template>
<script setup lang="ts">
import {
	Alert,
	Badge,
	Button,
	Checkbox,
	Dialog,
	FormControl,
	Progress,
	Skeleton,
	toast,
} from 'frappe-ui'
import { CalendarClock, CircleCheck, Lock, Timer } from 'lucide-vue-next'
import { quizAnswerStorageKey } from '@/utils/quizStorage'
import {
	computed,
	inject,
	nextTick,
	onMounted,
	onUnmounted,
	provide,
	reactive,
	ref,
	toRaw,
	useId,
	watch,
} from 'vue'
import { useFrappeGetCall, useFrappePostCall, useFrappeMutation } from '@/data'
import type { FrappeError } from '@/data'
import { timeAgo } from '@/utils/format'
import { isFullscreenSupported, violationLabel } from '@/utils/proctoring'
import { useQuizFullscreen } from '@/composables/useQuizFullscreen'
import { useAssessmentSchedule } from '@/composables/useAssessmentSchedule'
import { quizScheduleNotice } from '@/utils/quizSchedule'
import { markLessonProgress } from '@/utils/markLessonProgress'
import { resourceErrorMessage } from '@/utils/resource'
import ResponsiveListView from '@/components/ResponsiveListView.vue'
import RichTextEditor from '@/components/RichTextEditor.vue'
import router from '@/router'
import { studentViewMode } from '@/composables/useStudentView'
import QuizActivityLog from '@/components/Quiz/QuizActivityLog.vue'
import ProctoringMonitor from '@/components/ProctoringMonitor.vue'
import EmptyStateLayout from '@/components/Layouts/EmptyStateLayout.vue'
import AssessmentCard from '@/components/Assessment/AssessmentCard.vue'
import AssessmentCardHeader from '@/components/Assessment/AssessmentCardHeader.vue'
import OptionRow from '@/components/Assessment/OptionRow.vue'
import FeedbackBanner from '@/components/Assessment/FeedbackBanner.vue'
import QuizStats from '@/components/Assessment/QuizStats.vue'
import LessonNavButtons from '@/components/LessonNavButtons.vue'
import { lessonNav } from '@/utils/lessonNav'
import { attemptsLeftLabel, formatQuizSubtitle } from '@/utils/quizSummary'
import type {
	AnswerCheck,
	AnswerVerdict,
	ExpiredQuizAttempt,
	QuizAttempt,
	QuizAttemptStart,
	QuizDetails,
	QuizQuestionDetails,
	QuizQuestionRow,
	QuizAnswerResult,
	QuizSubmissionResult,
	QuizWithQuestions,
	SavedAnswer,
	SessionUser,
	StoredViolationRow,
	ViolationEvent,
} from '@/types'

type Answer = string | null | undefined
type SubmissionReason =
	| 'manual'
	| 'timer_expired'
	| 'max_violations'
	| 'browser_closed'
	| 'left_page'

const user = inject<SessionUser>('$user')!
const activeQuestion = ref(0)
const currentQuestion = ref('')
const MAX_OPTIONS = 10
const selectedOptions = ref<number[]>(Array(MAX_OPTIONS).fill(0))

const showAnswers = reactive<AnswerVerdict[]>([])
const questions = ref<QuizQuestionRow[]>([])
const attemptedQuestions = ref<number[]>([])
// Answered before the page was opened again, so there is nothing left to check in them.
const answeredEarlier = ref<string[]>([])
const reviewQuestions = ref<number[]>([])
const showSubmissionConfirmation = ref(false)
const possibleAnswer = ref<string | null>(null)
const timer = ref(0)
let timerInterval: ReturnType<typeof setInterval> | undefined
const violationCount = ref(0)
const proctoringActive = ref(false)
// A proctored attempt in progress: the monitor is watching and the count shows.
const proctoringRunning = computed(
	() =>
		activeQuestion.value > 0 &&
		!quizSubmission.data &&
		!!quiz.data?.enable_proctoring
)
const cameraReady = ref(false)
const violationLog = ref<ViolationEvent[]>([])
const submissionReason = ref<SubmissionReason | ''>('')
let submitTimeout: ReturnType<typeof setTimeout> | undefined

const props = withDefaults(
	defineProps<{
		quizName: string
		// Author preview: rendered as shipped, but writes nothing. A submission
		// here would be real, notify, and spend one of the author's attempts.
		preview?: boolean
		inVideo?: boolean
		backToVideo?: () => void
		isEmbeddedInLesson?: boolean
	}>(),
	{
		preview: false,
		inVideo: false,
		backToVideo: () => {},
		isEmbeddedInLesson: false,
	}
)

const quizContainer = ref<HTMLElement | null>(null)
const fullscreenReturnButton = ref<{ $el?: HTMLElement } | HTMLElement | null>(
	null
)
const showFullscreenLeaveConfirmation = ref(false)
const isDeviceFullscreenSupported = computed(() => isFullscreenSupported())

const isFullscreenEnforced = computed<boolean>(() => {
	if (props.preview || props.inVideo || props.isEmbeddedInLesson) {
		return false
	}
	return Boolean(quiz.data?.enforce_fullscreen)
})

const isQuizInProgress = computed<boolean>(
	() =>
		activeQuestion.value > 0 &&
		!quizSubmission.data &&
		!isSubmitting.value &&
		!submitting
)

const isProctoringActive = computed<boolean>(() =>
	Boolean(quiz.data?.enable_proctoring && proctoringActive.value)
)

const {
	isFullscreenActive,
	fullscreenTeleportTarget,
	showFullscreenWarning,
	fullscreenEntryFailed,
	enterFullscreenForQuiz,
	exitFullscreenSafe,
	clearGraceTimer,
	restoreLockIfNeeded,
	resetFullscreenState,
} = useQuizFullscreen({
	quizContainer,
	isEnforced: isFullscreenEnforced,
	isQuizInProgress,
	isProctoringActive,
	onViolation: (eventType) => handleViolation(eventType),
})

const isFullscreenLocked = computed(
	() =>
		isFullscreenEnforced.value &&
		activeQuestion.value > 0 &&
		!quizSubmission.data &&
		!isSubmitting.value &&
		!showSubmissionConfirmation.value &&
		!showLeaveConfirmation.value &&
		!showFullscreenLeaveConfirmation.value &&
		showFullscreenWarning.value
)

// Direct frappe-ui overlays (such as the submission confirmation and leave
// dialogs) into the active full-screen container so they appear in front of the
// browser's top-layer fullscreen element instead of hidden behind on <body>.
provide(
	Symbol.for('frappe-ui:portal-target'),
	computed(() => (isFullscreenActive.value ? quizContainer.value : undefined))
)

const goFullScreen = async (): Promise<void> => {
	const entered = await enterFullscreenForQuiz()
	if (!entered) {
		toast.error(
			__(
				'Could not enter full-screen mode. Please allow full-screen mode and try again.'
			)
		)
	}
}

const confirmFullscreenExitLeave = (): void => {
	showFullscreenLeaveConfirmation.value = false
	showFullscreenWarning.value = false
	clearGraceTimer()
	recordCurrentAttempt()
	if (quiz.data?.enable_proctoring) {
		submissionReason.value = 'left_page'
		submitQuiz('left_page')
	} else {
		submitQuiz('manual')
	}
}

onMounted(() => {
	window.addEventListener('pagehide', handlePageHide)
	window.addEventListener('beforeunload', handleBeforeUnload)
})

// Leaving a proctored attempt for another page in the app was a free way out to
// look up answers: no tab switch, no page unload, so nothing noticed. Asked
// first, then submitted like closing the tab. A router-wide guard rather than
// onBeforeRouteLeave: a lesson mounts this outside its route's view.
const showLeaveConfirmation = ref(false)
let settleLeave: ((leave: boolean) => void) | null = null

const confirmLeave = (): Promise<boolean> =>
	new Promise((resolve) => {
		settleLeave = resolve
		showLeaveConfirmation.value = true
	})

const answerLeave = (leave: boolean): void => {
	showLeaveConfirmation.value = false
	settleLeave?.(leave)
	settleLeave = null
}

// Leaving waits for the save: a rejected one (the schedule closing while the
// dialog was open, say) keeps the learner on the quiz instead of losing the
// attempt. A submit already under way is this attempt's, so the guard waits for
// it rather than send a second one, which could spend another attempt.
const removeLeaveGuard = router.beforeEach(async (to, from) => {
	if (props.preview || !proctoringRunning.value) return true
	if (to.fullPath === from.fullPath) return true
	if (submitting) return submitting
	if (!(await confirmLeave())) return false
	// The dialog can stay open while the timer or the violation cap submits the
	// attempt: wait for that submit, or go if it already landed. Never a second.
	if (submitting) return submitting
	if (!proctoringRunning.value) return true
	recordCurrentAttempt()
	submissionReason.value = 'left_page'
	beginSubmitting()
	const saving = submitting!
	createSubmission('left_page')
	const saved = await saving
	// The learner stays on a live attempt, and handleViolation ignores every
	// event while a submission reason is set, so proctoring would stop counting.
	if (!saved && submissionReason.value === 'left_page')
		submissionReason.value = ''
	return saved
})

// Closing the dialog any other way (Escape, the backdrop) is staying.
watch(showLeaveConfirmation, (open) => {
	if (!open && settleLeave) answerLeave(false)
})

onUnmounted(() => {
	removeLeaveGuard()
	window.removeEventListener('pagehide', handlePageHide)
	window.removeEventListener('beforeunload', handleBeforeUnload)
	clearGraceTimer()
	stopTimer()
})

// Oldest first. violationLog is built newest-first for the on-screen activity
// list, but the server derives the stored violation count from this payload, so
// it ships in the order the events actually happened.
// withFrames=false for the pagehide beacon: browsers cap beacon payloads at
// ~64KB, and a handful of base64 stills would push it over and drop the
// submission entirely. The events matter more there than the pictures of them.
const serialiseViolationLog = (withFrames = true): string =>
	JSON.stringify(
		[...violationLog.value]
			.reverse()
			.map(({ frame, ...event }) => (withFrames ? { ...event, frame } : event))
	)

const handlePageHide = (): void => {
	sendSubmitBeacon('browser_closed')
}

// A beacon, not a resource call: it still goes out when the page, or the quiz
// with it, is going away, which is exactly when this is sent. A request already
// in flight is this attempt's, so no beacon. A submit still in its 500ms wait
// would die with the page: the beacon takes it over, with its reason.
const sendSubmitBeacon = (reason: SubmissionReason): void => {
	if (props.preview) return
	if (submitTimeout) {
		clearTimeout(submitTimeout)
		submitTimeout = undefined
		reason = submissionReason.value || reason
	}
	if (
		activeQuestion.value > 0 &&
		!quizSubmission.loading &&
		!quizSubmission.data &&
		quiz.data
	) {
		const params = new URLSearchParams({
			quiz: quiz.data.name,
			results: localStorage.getItem(answerStorageKey.value) || '[]',
			violation_count: String(violationCount.value),
			submission_reason: reason,
		})
		if (window.csrf_token) params.set('csrf_token', window.csrf_token)
		if (violationLog.value.length) {
			params.set('violation_events', serialiseViolationLog(false))
		}

		navigator.sendBeacon(
			'/api/method/lms.lms.doctype.lms_quiz.lms_quiz.submit_quiz',
			params
		)
	}
}

const handleBeforeUnload = (event: BeforeUnloadEvent): void => {
	if (activeQuestion.value > 0 && !quizSubmission.data) {
		recordCurrentAttempt()
		event.preventDefault()
		event.returnValue = ''
	}
}

// Quiz doc + every question's content in one round trip. The lesson-side
// quiz used to fetch the quiz, then fire one get_question_details per
// question as the learner advanced. Pulling them all up front lets the
// activeQuestion watcher read from a local map instead of round-tripping.
const questionsByName = ref<Record<string, QuizQuestionDetails>>({})
// Native radios group by name across the page, and a lesson can show two quizzes.
const optionGroup = useId()
const questionTextId = useId()
const summaryHeading = ref<HTMLElement | null>(null)

// Data drives the questions and timer, not onSuccess: a remount can be served
// from the cache without a fetch of its own.
const quizRead = useFrappeGetCall<{ message: QuizWithQuestions }>(
	'lms.lms.doctype.lms_quiz.lms_quiz.get_quiz_with_questions',
	() => ({
		quiz: props.quizName,
		// Lesson blocks mount outside the page's provide(), so read the URL.
		student_view: studentViewMode(router.currentRoute.value.query.studentView),
	})
)

const quiz = reactive({
	data: computed<QuizDetails | null>(() => {
		const doc = quizRead.data.value?.message?.quiz
		return doc ? { ...doc, duration: parseInt(String(doc.duration)) } : null
	}),
	error: quizRead.error,
	loading: quizRead.isValidating,
	reload: () => quizRead.mutate(),
})

const answerStorageKey = computed(() =>
	quizAnswerStorageKey(user.data?.name, quiz.data?.name)
)

// A shared link reaches students who are not in a course or batch that uses the
// quiz. The server refuses them, and without this the page rendered nothing.
const noQuizAccess = computed(() => quiz.error?.exc_type === 'PermissionError')

const quizErrorTitle = computed(() =>
	noQuizAccess.value
		? __("You don't have access to this quiz")
		: __("This quiz couldn't load")
)

const populateQuestions = () => {
	const data = quiz.data
	const rawQuestions = Array.isArray(data?.questions) ? data.questions : []
	// Drop rows whose linked question no longer resolves (e.g. the question
	// was deleted while still referenced by the quiz). Keeping a phantom row
	// lets questionDetails.data go null mid-quiz and crash getAnswers and the
	// unload handlers, which, since the quiz now mounts inline in the lesson,
	// blanks the whole lesson view. Learners get no question content until
	// they start (the attempt draws it), so their rows only count questions.
	const resolvable = Object.keys(questionsByName.value).length
		? rawQuestions.filter(
				(row: QuizQuestionRow) =>
					row?.question && questionsByName.value[row.question]
		  )
		: rawQuestions
	if (data?.shuffle_questions) {
		let next = shuffleArray([...resolvable])
		if (data.limit_questions_to) {
			next = next.slice(0, data.limit_questions_to)
		}
		questions.value = next
	} else {
		questions.value = resolvable
	}
}

const setupTimer = () => {
	// resetQuiz() reaches here from the quizName watcher, which fires before the
	// new quiz has loaded — and on the very first navigation quiz.data is still
	// null. Throwing here would abort the watcher before it can reload.
	if (quiz.data?.duration) {
		timer.value = quiz.data.duration * 60
	}
}

const stopTimer = () => {
	clearInterval(timerInterval)
	timerInterval = undefined
	// submitQuiz() defers createSubmission() by 500ms so the last answer can be
	// written to localStorage first. Left pending, it fires against an unmounted
	// or already-switched component and marks progress on the wrong lesson.
	// A cancelled submit is no longer in flight, so the next one (the timer's own,
	// on expiry) may go out; otherwise it would be dropped and the attempt lost.
	if (submitTimeout) {
		clearTimeout(submitTimeout)
		submitTimeout = undefined
		endSubmitting(false)
	}
}

const startTimer = () => {
	// The same instance can start a quiz more than once — a retake, or the
	// component reused for another quiz. Without this, each start leaves the
	// previous interval running and every one of them submits on expiry.
	stopTimer()
	timerInterval = setInterval(() => {
		timer.value--
		if (timer.value == 0) {
			clearInterval(timerInterval)
			timerInterval = undefined
			// A submit already on its way ends the attempt: let it go rather than
			// cancel it. If it fails, the learner resubmits, as after any failure;
			// an automatic retry could record a second submission (see onError).
			if (submitting) return
			stopTimer()
			submitQuiz('timer_expired')
		}
	}, 1000)
}

const formatTimer = (seconds: number): string => {
	const hrs = Math.floor(seconds / 3600)
		.toString()
		.padStart(2, '0')
	const mins = Math.floor((seconds % 3600) / 60)
		.toString()
		.padStart(2, '0')
	const secs = (seconds % 60).toString().padStart(2, '0')
	return hrs != '00' ? `${hrs}:${mins}:${secs}` : `${mins}:${secs}`
}

const timerUrgency = computed(() => {
	if (!quiz.data?.duration) return 'normal'
	const pct = timer.value / (quiz.data.duration * 60)
	if (pct <= 0.1) return 'critical'
	if (pct <= 0.25) return 'warning'
	return 'normal'
})

// frappe-ui 1.0 has no orange Badge theme; amber is the warning tone.
const timerTheme = computed<'red' | 'amber' | 'gray'>(() => {
	if (timerUrgency.value === 'critical') return 'red'
	if (timerUrgency.value === 'warning') return 'amber'
	return 'gray'
})

const attemptsLeft = computed(() => {
	if (!quiz.data?.max_attempts) return null
	return Math.max(quiz.data.max_attempts - (attempts.data?.length ?? 0), 0)
})

const quizSubtitle = computed(() =>
	formatQuizSubtitle(
		questions.value.map(
			(row) => questionsByName.value[row.question]?.type ?? row.type
		),
		quiz.data?.passing_percentage
	)
)

// Each tip with the icon that says what it is about.
interface Tip {
	icon: string
	text: string
}

const introTips = computed<Tip[]>(() => {
	if (!quiz.data) return []
	const proctored = quiz.data.enable_proctoring
	const tips: Tip[] = []
	if (props.inVideo)
		tips.push({
			icon: 'lucide-play',
			text: __('Complete the quiz to continue the video.'),
		})
	if (!proctored) {
		tips.push(
			{
				icon: 'lucide-flag',
				text: __(
					'Use "Mark for Review" to flag questions you want to revisit before submitting.'
				),
			},
			{
				icon: 'lucide-list',
				text: __(
					'Answer all questions before you submit. You can navigate freely between them.'
				),
			}
		)
	}
	tips.push({
		icon: 'lucide-circle-alert',
		text: proctored
			? __(
					'Closing, refreshing or leaving this page will submit your quiz automatically.'
			  )
			: __(
					'Closing or refreshing the page will submit your quiz automatically.'
			  ),
	})
	if (quiz.data.duration) {
		tips.push({
			icon: 'lucide-timer',
			text: __('The timer starts as soon as you begin.'),
		})
	}
	if (!proctored && quiz.data.duration) {
		tips.push({
			icon: 'lucide-alarm-clock',
			text: __(
				'The quiz will be submitted automatically when the timer runs out.'
			),
		})
	}
	if (quiz.data.enable_negative_marking) {
		tips.push({
			icon: 'lucide-minus-circle',
			text: __('Wrong answers deduct {0} {1}.').format(
				quiz.data.marks_to_cut,
				quiz.data.marks_to_cut == 1 ? __('mark') : __('marks')
			),
		})
	}
	return tips
})

const proctoringRules = computed(() => [
	{
		icon: 'lucide-eye-off',
		title: __('Face must be visible'),
		hint: __('Looking away for too long counts as a violation.'),
	},
	{
		icon: 'lucide-users',
		title: __('One person only'),
		hint: __('Multiple faces in the frame will be flagged.'),
	},
	{
		icon: 'lucide-monitor-x',
		title: __('Stay on this tab'),
		hint: __('Switching tabs or minimizing the window is flagged immediately.'),
	},
	{
		icon: 'lucide-camera-off',
		title: __('Keep camera connected'),
		hint: __('Disconnecting your camera counts as a violation.'),
	},
])

const choiceCorrect = computed(
	() => !showAnswers.some((answer) => answer == 0 || answer == 2)
)

// Each answer is keyed by its place among the answers shown, A for the first.
const optionLetter = (index: number): string => {
	let place = 0
	for (let i = 1; i <= index; i++)
		if (questionDetails.data?.[`option_${i}`]) place++
	return String.fromCharCode(64 + place)
}

// After Check: 1 a right pick, 2 a right answer not picked, 0 a wrong pick.
const optionState = (index: number) => {
	if (!showAnswers.length)
		return selectedOptions.value[index - 1] ? 'selected' : 'idle'
	const verdict = showAnswers[index - 1]
	if (verdict == 1 || verdict == 2) return 'right'
	if (verdict == 0) return 'wrong'
	return 'faded'
}

// Spoken in place of the tag, which says right or wrong only by its colour.
const optionVerdict = (index: number): string => {
	if (!showAnswers.length) return ''
	const verdict = showAnswers[index - 1]
	if (verdict == 1) return __('Your answer, correct')
	if (verdict == 2) return __('Correct answer')
	if (verdict == 0) return __('Your answer, incorrect')
	return ''
}

const optionTag = (index: number): string => {
	if (!showAnswers.length) return ''
	const verdict = showAnswers[index - 1]
	if (verdict == 2) return __('Right answer')
	if (verdict == 0 || verdict == 1) return __('Your answer')
	return ''
}

// Start and the count wait for the learner's attempts, or a used-up quiz would offer
// Start until they load. A preview loads the author's own, which say nothing.
const attemptsReady = computed(
	() => props.preview || !quiz.data?.max_attempts || attempts.data != null
)
const attemptsUnknown = computed(() => !attemptsReady.value && !!attempts.error)

// A preview submits nothing, so the author's own attempts never use it up.
const attemptsExhausted = computed(
	() =>
		!props.preview &&
		!!quiz.data?.max_attempts &&
		(attempts.data?.length ?? 0) >= quiz.data.max_attempts
)

const { now, scheduleBlockReason, scheduleBlocked } = useAssessmentSchedule(
	() => quiz.data,
	{
		opensOn: (date) => __('This quiz opens on {0}.').format(date),
		ended: () => __('The schedule for this quiz has ended.'),
	}
)

const SCHEDULE_ICONS = {
	not_started: CalendarClock,
	open: CalendarClock,
	closing_soon: Timer,
	ended: Lock,
}

// While the quiz is open the notice sits beside Start, so it goes when there
// is nothing to start.
const scheduleNotice = computed(() => {
	if (
		!scheduleBlocked.value &&
		(!questions.value.length || attemptsExhausted.value)
	)
		return null
	return quizScheduleNotice(quiz.data, now.value)
})

watch(scheduleBlockReason, (reason, previous) => {
	// Questions are withheld while blocked; once the window opens, refetch so
	// Start can load real prompts without a full page reload.
	if (previous && !reason && !Object.keys(questionsByName.value).length) {
		quiz.reload()
	}
})

const shuffleArray = <T>(array: T[]): T[] => {
	for (let i = array.length - 1; i > 0; i--) {
		const j = Math.floor(Math.random() * (i + 1))
		;[array[i], array[j]] = [array[j], array[i]]
	}
	return array
}

watch(
	quizRead.data,
	(body) => {
		if (!body) return
		// A copy: checking an answer writes explanations into these rows.
		questionsByName.value = structuredClone(
			toRaw(body.message?.questions_by_name || {})
		)
		populateQuestions()
		setupTimer()
	},
	{ immediate: true }
)

// Asked for once the quiz says it caps attempts; null until then and after a switch.
const attemptsOf = ref<string | null>(null)
const attemptsRead = useFrappeGetCall<{ message: QuizAttempt[] }>(
	() =>
		attemptsOf.value
			? 'lms.lms.doctype.lms_quiz_submission.lms_quiz_submission.get_own_attempts'
			: null,
	() => ({ quiz: attemptsOf.value }),
	undefined,
	{ keepPreviousData: false }
)

const attempts = reactive({
	data: computed(() =>
		attemptsRead.data.value?.message?.map((submission, index) => ({
			...submission,
			creation: timeAgo(submission.creation),
			idx: index + 1,
		}))
	),
	error: attemptsRead.error,
	loading: attemptsRead.isValidating,
	reload: () => {
		const name = quiz.data?.name ?? null
		if (name && attemptsOf.value === name) attemptsRead.mutate()
		else attemptsOf.value = name
	},
	reset: () => (attemptsOf.value = null),
})

watch(
	() => quiz.data,
	() => {
		if (quiz.data) {
			populateQuestions()
		}
		if (quiz.data && quiz.data.max_attempts) {
			attempts.reload()
			resetQuiz()
		}
	}
)

const { call: sendSubmission, loading: submissionLoading } = useFrappePostCall<{
	message: QuizSubmissionResult
}>('lms.lms.doctype.lms_quiz.lms_quiz.submit_quiz')

const quizSubmission = reactive({
	data: null as QuizSubmissionResult | null,
	loading: submissionLoading,
})

watch(isFullscreenLocked, async (locked) => {
	if (!locked) return
	await nextTick()
	const target = fullscreenReturnButton.value
	const el = target && '$el' in target ? target.$el : target
	el?.focus?.()
})

// Mirror the previous createResource shape ({ data: ... }) so existing
// template refs (questionDetails.data.option_X, etc.) keep working. We
// just pull the row from the pre-fetched map instead of an API call.
const questionDetails = reactive<{ data: QuizQuestionDetails | null }>({
	data: null,
})

watch(activeQuestion, (value) => {
	if (value <= 0) return
	// Read from the local `questions` array. That's the shuffled / limited
	// copy populateQuestions built. `quiz.data.questions` is the raw,
	// un-shuffled list and can be a different length when limit_questions_to
	// is set.
	const row = questions.value[value - 1]
	if (!row?.question) return
	currentQuestion.value = row.question
	questionDetails.data = questionsByName.value[currentQuestion.value] || null
	if (
		!quiz.data?.show_answers ||
		answeredEarlier.value.includes(currentQuestion.value)
	) {
		loadSavedAnswers()
	}
})

const switchQuestion = (questionNumber: number): void => {
	const answers = getAnswers()
	if (answers.length) {
		if (!attemptedQuestions.value.includes(activeQuestion.value)) {
			attemptedQuestions.value.push(activeQuestion.value)
		}
		addToLocalStorage()
		resetQuestion()
	}

	if (questionNumber < 1 || questionNumber > questions.value.length) return
	activeQuestion.value = questionNumber
}

const readSavedAnswers = (): SavedAnswer[] | null =>
	JSON.parse(localStorage.getItem(answerStorageKey.value) ?? 'null')

const loadSavedAnswers = (): void => {
	const details = questionDetails.data
	const quizData = readSavedAnswers()
	if (quizData && details) {
		const localQuestion = quizData.find(
			(q) => q.question_name == currentQuestion.value
		)
		if (localQuestion) {
			const localAnswers = localQuestion.answer
			if (localAnswers.length) {
				if (details.type == 'Choices') {
					localAnswers.forEach((answer) => {
						for (let i = 1; i <= MAX_OPTIONS; i++) {
							if (details[`option_${i}`] == answer) {
								selectedOptions.value[i - 1] = 1
							}
						}
					})
				} else {
					possibleAnswer.value = localAnswers[0] ?? null
				}
			}
		}
	}
}

watch(
	() => props.quizName,
	(newName) => {
		if (newName) {
			// The lesson-level quiz is not keyed at its mount site, so moving
			// between two lessons that both carry a quiz reuses this instance
			// instead of remounting it. Reloading alone leaves the previous
			// quiz's answers, flagged questions and submission on screen.
			stopTimer()
			resetQuiz()
			// Only on a genuine quiz switch, never from resetQuiz() itself — that is
			// also the "Try Again" handler, and nulling attempts there leaves the
			// start card with neither a Start button nor the exceeded-attempts
			// message, both of which read attempts.data?.length.
			attempts.reset()
			// A submission already in flight is NOT aborted: the POST has reached the
			// server and the attempt is spent either way, so cancelling the client
			// would only hide the result. It is ignored instead, by submittedQuiz.
			quiz.reload()
		}
	}
)

// The server draws the attempt's questions and keeps its clock; resuming an
// open attempt returns the same draw and the time it has left.
const { call: startAttempt, loading: attemptLoading } = useFrappePostCall<{
	message: QuizAttemptStart | ExpiredQuizAttempt
}>('lms.lms.doctype.lms_quiz_attempt.lms_quiz_attempt.start_quiz_attempt')

const startAttemptMutation = useFrappeMutation({ run: startAttempt })

const startQuiz = async (): Promise<void> => {
	if (scheduleBlocked.value) return
	if (!quiz.data || !questions.value.length || quiz.loading) return
	if (isFullscreenEnforced.value && !isFullscreenActive.value) {
		const entered = await enterFullscreenForQuiz()
		if (!entered) {
			return
		}
	}
	// Neither in an author preview. Nothing may be submitted there, so a countdown
	// would reach zero with no way to end the attempt and the camera would stay on
	// with it, and a violation cap would do the same.
	if (props.preview) return beginAttempt()
	const name = quiz.data.name
	startAttemptMutation.run(
		{ quiz: name },
		{
			onSuccess({ message: data }) {
				if (data && 'expired_result' in data) {
					quizSubmission.data = data.expired_result
					activeQuestion.value = 1
					if (quiz.data?.max_attempts) attempts.reload()
					void exitFullscreenSafe()
					return
				}
				questionsByName.value = {
					...questionsByName.value,
					...data.questions_by_name,
				}
				const rows = new Map(
					(quiz.data?.questions ?? []).map((row) => [row.question, row])
				)
				questions.value = data.questions
					.filter((name) => questionsByName.value[name])
					.map((name) => rows.get(name) ?? { question: name })
				if (data.seconds_left !== null) timer.value = data.seconds_left
				if (data.resumed) resumeAttempt(data)
				else beginAttempt()
				if (quiz.data?.duration) startTimer()
				if (quiz.data?.enable_proctoring) proctoringActive.value = true
			},
			onError(error) {
				toast.error(
					resourceErrorMessage(error, __('Could not start the quiz.'))
				)
			},
		}
	)
}

const beginAttempt = () => {
	activeQuestion.value = 1
	attemptStartedAt = Date.now()
	localStorage.removeItem(answerStorageKey.value)
}

// The server kept the answers checked so far, and refuses to check one twice.
const resumeAttempt = ({ questions: drawn, checked }: QuizAttemptStart) => {
	attemptStartedAt = Date.now()
	const saved = (readSavedAnswers() ?? []).filter((row) =>
		drawn.includes(row.question_name)
	)
	localStorage.setItem(answerStorageKey.value, JSON.stringify(saved))
	answeredEarlier.value = [...checked, ...saved.map((row) => row.question_name)]
	const isAnswered = (row: QuizQuestionRow) =>
		answeredEarlier.value.includes(row.question)
	questions.value.forEach((row, index) => {
		if (isAnswered(row)) attemptedQuestions.value.push(index + 1)
	})
	const next = questions.value.findIndex((row) => !isAnswered(row))
	activeQuestion.value = next === -1 ? questions.value.length : next + 1
}

// The stored log, read back after submitting. It is the same rows an instructor
// sees, and unlike the client's own list it carries the camera stills as file URLs
// rather than data: URIs.
const storedViolationLog = useFrappeGetCall<{ message: StoredViolationRow[] }>(
	() =>
		quizSubmission.data?.submission
			? 'lms.lms.quizzes.violations.get_quiz_violation_logs'
			: null,
	() => ({ submission: quizSubmission.data?.submission })
)

// The summary replaces the question in place, so move focus onto it or a
// screen reader user is left on a control that no longer exists. Only after a
// submit here: a result that just loads should not pull focus.
watch(
	() => quizSubmission.data,
	async (submission) => {
		if (submission) {
			void exitFullscreenSafe()
		}
		if (!submission || !submissionReason.value) return
		await nextTick()
		summaryHeading.value?.focus()
	}
)

// This attempt's own list first: it is the same events, and it carries the time
// into the attempt, which the stored rows (site-time timestamps) cannot give. The
// stored log stands in when this page has none of its own.
const summaryLog = computed<ViolationEvent[]>(() =>
	violationLog.value.length
		? violationLog.value
		: (storedViolationLog.data.value?.message ?? []).map(
				(row: StoredViolationRow) => ({
					eventType: row.event_type,
					severity: row.severity,
					timestamp: row.timestamp,
					frame: row.frame,
				})
		  )
)

let attemptStartedAt: number | null = null
const secondsIntoAttempt = (): number | undefined =>
	attemptStartedAt === null ? undefined : (Date.now() - attemptStartedAt) / 1000

const passed = computed(() => {
	const result = quizSubmission.data
	if (!result) return false
	if (typeof result.pass === 'boolean') return result.pass
	return result.percentage >= (quiz.data?.passing_percentage ?? 0)
})

// Only the counts that apply: a check that was answered in full says nothing of unanswered.
const answerCounts = computed(() => {
	const result = quizSubmission.data
	if (result?.correct === undefined) return []
	return [
		{ label: __('{0} correct').format(result.correct), count: 1 },
		{ label: __('{0} to revisit').format(result.wrong), count: result.wrong },
		{
			label: __('{0} not answered').format(result.unanswered),
			count: result.unanswered,
		},
	].filter((row) => row.count)
})

const resultPercent = computed(() =>
	Math.round(quizSubmission.data?.percentage ?? 0)
)
const passMark = computed(() => Number(quiz.data?.passing_percentage) || 0)
const resultTone = computed(() =>
	passed.value ? 'text-ink-green-6' : 'text-ink-amber-5'
)
const verdict = computed(() => {
	if (!passed.value) return __('Not passed yet')
	return resultPercent.value >= 100
		? __('Passed. Every answer right.')
		: __('Passed')
})

// Each question of the attempt, with how it went; folded until asked for.
const answersOpen = ref(false)
const answerList = computed(() => quizSubmission.data?.answers ?? [])
const answerLabel = (answer: QuizAnswerResult): string => {
	if (answer.correct === true) return __('Correct')
	if (answer.correct === false) return __('Revisit')
	return __('Not answered')
}
const answerTone = (answer: QuizAnswerResult): string => {
	if (answer.correct === true) return 'text-ink-green-7'
	if (answer.correct === false) return 'text-ink-red-6'
	return 'text-ink-gray-6'
}

// Ending on the violation cap is the instructor's call to undo, not a retry.
const endedOnViolations = computed(
	() =>
		!!quiz.data?.enable_proctoring &&
		submissionReason.value === 'max_violations'
)

const endedNote = computed(() => {
	if (endedOnViolations.value) {
		return __(
			'Submitted automatically after {0} of {0} violations. If you wish to try again, reach out to the instructor.'
		).format(quiz.data?.max_violations)
	}
	if (submissionReason.value === 'timer_expired') {
		return __('Submitted automatically when the time ran out.')
	}
	return ''
})

const attemptsRemain = computed(
	() =>
		!quiz.data?.max_attempts ||
		(attempts.data?.length ?? 0) < quiz.data.max_attempts
)

const canRetake = computed(
	() => attemptsRemain.value && !endedOnViolations.value
)

// Ending on violations says what to do next in the line above it.
const retakeNote = computed(() => {
	if (endedOnViolations.value) return ''
	if (!attemptsRemain.value) return __('No attempts left.')
	return attemptsLeft.value === null
		? ''
		: attemptsLeftLabel(attemptsLeft.value)
})

const handleViolation = (
	eventType: string,
	frame: string | null = null
): void => {
	if (submissionReason.value || quizSubmission.loading || quizSubmission.data)
		return
	violationCount.value++
	violationLog.value.unshift({
		eventType,
		severity: 'violation',
		timestamp: new Date().toISOString(),
		frame,
		elapsed: secondsIntoAttempt(),
	})
	const remaining = (quiz.data?.max_violations ?? 0) - violationCount.value
	if (remaining <= 0) {
		submitQuiz('max_violations')
	} else {
		const label = violationLabel(eventType) || __('Proctoring violation')
		toast.warning(__('{0}. Remaining: {1}').format(label, remaining))
	}
}

const handleWarning = (
	eventType: string,
	frame: string | null = null
): void => {
	// Deduplicate consecutive warnings of the same type
	if (
		violationLog.value[0]?.eventType === eventType &&
		violationLog.value[0]?.severity === 'warning'
	)
		return
	violationLog.value.unshift({
		eventType,
		severity: 'warning',
		timestamp: new Date().toISOString(),
		frame,
		elapsed: secondsIntoAttempt(),
	})
}

const markAnswer = (index: number): void => {
	if (!questionDetails.data?.multiple)
		selectedOptions.value.splice(
			0,
			selectedOptions.value.length,
			...Array(MAX_OPTIONS).fill(0)
		)
	selectedOptions.value[index - 1] = selectedOptions.value[index - 1] ? 0 : 1
}

const getAnswers = (): Answer[] => {
	const answers: Answer[] = []
	const details = questionDetails.data
	if (!details) return answers
	if (details.type == 'Choices') {
		selectedOptions.value.forEach((value, index) => {
			if (value) answers.push(details[`option_${index + 1}`])
		})
	} else {
		answers.push(possibleAnswer.value)
	}

	return answers
}

const { call: sendAnswerCheck, loading: answerCheckLoading } =
	useFrappePostCall<{
		message: AnswerCheck
	}>('lms.lms.doctype.lms_quiz_attempt.lms_quiz_attempt.check_answer')

const sendAnswerCheckMutation = useFrappeMutation({ run: sendAnswerCheck })

const checkAnswer = (): void => {
	if (answerCheckLoading.value) return
	const answers = getAnswers()
	const details = questionDetails.data
	if (!quiz.data || !details) return
	if (!answers.length) {
		toast.warning(__('Please select an option'))
		return
	}

	const params = {
		quiz: quiz.data.name,
		question: currentQuestion.value,
		answers,
	}
	sendAnswerCheckMutation.run(params, {
		onSuccess({ message: { result: data, explanations } }) {
			Object.assign(details, explanations)
			if (details.type == 'Choices' && Array.isArray(data)) {
				selectedOptions.value.forEach((option, index) => {
					if (option) {
						showAnswers[index] = data[index]
					} else if (data[index] == 2) {
						showAnswers[index] = 2
					} else {
						showAnswers[index] = undefined
					}
				})
			} else if (!Array.isArray(data)) {
				showAnswers.push(data)
			}
			addToLocalStorage()
			if (!quiz.data?.show_answers) {
				resetQuestion()
			}
		},
		onError(error) {
			toast.error(
				resourceErrorMessage(error, __('Could not check your answer.'))
			)
		},
	})
}

const addToLocalStorage = (): void => {
	if (!quiz.data) return
	let quizData = readSavedAnswers()
	const questionData: SavedAnswer = {
		question_name: currentQuestion.value,
		answer: getAnswers(),
	}
	if (quizData) {
		const existingQuestion = quizData.find(
			(q) => q.question_name == questionData.question_name
		)
		if (existingQuestion) {
			existingQuestion.answer = questionData.answer
		} else {
			quizData.push(questionData)
		}
	} else {
		quizData = [questionData]
	}
	localStorage.setItem(answerStorageKey.value, JSON.stringify(quizData))
}

const nextQuestion = (): void => {
	if (!quiz.data?.show_answers) return
	if (questionDetails.data?.type == 'Open Ended') addToLocalStorage()
	resetQuestion()
}

const resetQuestion = () => {
	// Compare against the local `questions` array. `quiz.data.questions` is
	// the raw list and can be longer than what populateQuestions trimmed via
	// limit_questions_to.
	if (activeQuestion.value == questions.value.length) return
	activeQuestion.value = activeQuestion.value + 1
	selectedOptions.value.splice(
		0,
		selectedOptions.value.length,
		...Array(MAX_OPTIONS).fill(0)
	)
	showAnswers.length = 0
	possibleAnswer.value = null
}

// One promise for the submit in flight, from the moment it is asked for (submitQuiz
// can defer the request by 500ms) until the server answers: true once saved.
let submitting: Promise<boolean> | null = null
let settleSubmitting: ((saved: boolean) => void) | null = null
// The template's view of `submitting`, which is not reactive.
const isSubmitting = ref(false)

const beginSubmitting = (): void => {
	if (submitting) return
	submitting = new Promise((resolve) => (settleSubmitting = resolve))
	isSubmitting.value = true
}

const endSubmitting = (saved: boolean): void => {
	settleSubmitting?.(saved)
	submitting = null
	settleSubmitting = null
	isSubmitting.value = false
}

const submitQuiz = (reason: SubmissionReason = 'manual'): void => {
	// One submit at a time: the timer can expire, or Submit be pressed, while a
	// submit (a leave, say) is still on its way, and a second would be recorded too.
	if (submitting) return
	showFullscreenWarning.value = false
	clearGraceTimer()
	void exitFullscreenSafe()
	beginSubmitting()
	submissionReason.value = reason
	if (!quiz.data?.show_answers) {
		if (questionDetails.data?.type == 'Open Ended' || getAnswers().length) {
			addToLocalStorage()
		}
		submitTimeout = setTimeout(() => {
			submitTimeout = undefined
			createSubmission(reason)
		}, 500)
		return
	}
	createSubmission(reason)
}

const sendSubmissionMutation = useFrappeMutation({ run: sendSubmission })

const createSubmission = (reason: SubmissionReason = 'manual'): void => {
	if (props.preview) return endSubmitting(false)
	beginSubmitting()
	// Which quiz this submission belongs to. The component is reused across
	// lessons, so by the time the response lands props.quizName may have moved
	// on — and markLessonProgress() reads window.location.pathname at that
	// moment, which would credit whatever lesson is open by then.
	const submittedQuiz = props.quizName
	const params = {
		quiz: quiz.data?.name,
		results: localStorage.getItem(answerStorageKey.value) || '[]',
		violation_count: violationCount.value,
		submission_reason: reason,
		violation_events: serialiseViolationLog(),
	}
	sendSubmissionMutation.run(params, {
		onSuccess({ message }) {
			quizSubmission.data = message
			endSubmitting(true)
			proctoringActive.value = false
			void exitFullscreenSafe()
			if (props.quizName !== submittedQuiz) return
			markLessonProgress()
			if (quiz.data && quiz.data.max_attempts) attempts.reload()
			stopTimer()
		},
		onError(err: FrappeError) {
			endSubmitting(false)
			restoreLockIfNeeded()
			if (err.exc_type === 'MaximumAttemptsExceededError') {
				const errorMessage = err.messages?.[0] || err.message
				toast.error(__(errorMessage))
				setTimeout(() => {
					window.location.reload()
				}, 3000)
			} else {
				// Never re-submit automatically here. A failure can land after the
				// server already created the submission — or its response can simply
				// be lost — and a second POST would spend another attempt and record
				// a duplicate. Saving the violation log is best effort on the server,
				// so it can no longer be the thing that fails a submission; anything
				// reaching this branch is worth showing to the learner instead.
				toast.error(
					__(
						err?.messages?.[0] || 'Could not submit the quiz. Please try again.'
					)
				)
			}
		},
	})
}

const resetQuiz = () => {
	activeQuestion.value = 0
	selectedOptions.value.splice(
		0,
		selectedOptions.value.length,
		...Array(MAX_OPTIONS).fill(0)
	)
	showAnswers.length = 0
	possibleAnswer.value = null
	attemptedQuestions.value = []
	answeredEarlier.value = []
	reviewQuestions.value = []
	quizSubmission.data = null
	violationCount.value = 0
	proctoringActive.value = false
	cameraReady.value = false
	violationLog.value = []
	attemptStartedAt = null
	endSubmitting(false)
	submissionReason.value = ''
	showFullscreenLeaveConfirmation.value = false
	resetFullscreenState()
	void exitFullscreenSafe()
	// An AI course's check picks this learner's questions per attempt: the pick shown last time
	// has its answers revealed, so a retake asks the server for the next one.
	if (quiz.data?.personal_pick) {
		quiz.reload()
		return
	}
	populateQuestions()
	setupTimer()
}

const getInstructions = (question: QuizQuestionDetails): string => {
	if (question.type == 'Choices')
		if (question.multiple) return __('Choose all answers that apply')
		else return __('Choose one answer')
	else return __('Type your answer')
}

const handleSubmitClick = (): void => {
	if (!quiz.data?.show_answers) {
		recordCurrentAttempt()
		showSubmissionConfirmation.value = true
	} else {
		submitQuiz()
	}
}

const recordCurrentAttempt = () => {
	if (!getAnswers().length) return
	if (!attemptedQuestions.value.includes(activeQuestion.value)) {
		attemptedQuestions.value.push(activeQuestion.value)
	}
	addToLocalStorage()
}

const markForReview = (checked: boolean, questionNumber: number): void => {
	if (checked) {
		if (!reviewQuestions.value.includes(questionNumber)) {
			reviewQuestions.value.push(questionNumber)
		}
	} else {
		reviewQuestions.value = reviewQuestions.value.filter(
			(num) => num !== questionNumber
		)
	}
}

const getSubmissionColumns = () => {
	return [
		{
			label: __('No.'),
			key: 'idx',
			width: 1,
		},
		{
			label: __('Date'),
			key: 'creation',
			width: 2,
		},
		{
			label: __('Score'),
			key: 'score',
			align: 'left',
			width: 1,
		},
		{
			label: __('Score out of'),
			key: 'score_out_of',
			align: 'left',
			width: 1,
		},
		{
			label: __('Percentage'),
			key: 'percentage',
			align: 'left',
			width: 1,
		},
	]
}

const getSubmissionOptions = () => {
	return {
		selectable: false,
		showTooltip: false,
		emptyState: { title: __('No Quiz submissions found') },
	}
}
</script>
