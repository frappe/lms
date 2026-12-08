"""The example course a new site starts with: spotting a phishing email. It is written as a plan,
the same shape the plan drafter saves, so it is built the way an admin's own AI course is."""

TITLE = "Spot a phishing email"
# Shown on the course and batch cards, as an admin's own category would be.
CATEGORY = "Security"

PLAN = {
	"title": TITLE,
	"outcome": "Spot a phishing email or call, refuse to share a password or code, and report it fast.",
	"about": (
		"Most attacks on a team start with one message that looks normal. In about twenty minutes you "
		"learn the five signs of phishing with Lumi, decide what to do with a suspicious email, and "
		"practise saying no to a caller who wants your password. A short check at the end shows what "
		"stuck. Everything here works the same for email, chat and phone."
	),
	"acknowledgement_text": (
		"I will check before I click, never share a password or a code, and report suspicious messages."
	),
	"activities": [
		{
			"activity_type": "Lesson",
			"title": "The five signs of phishing",
			"summary": "What phishing is and the five signs that give it away.",
			"minutes": 8,
			"points": [
				{
					"heading": "Phishing pretends to be someone you trust",
					"body": (
						"A phishing message copies a bank, a delivery company, your IT team or your "
						"manager. It wants one thing from you: a click, a payment, or a password."
					),
				},
				{
					"heading": "Check who really sent it",
					"body": (
						"The name shown can say anything. Look at the full address: a domain that is "
						"slightly wrong, like paypa1.com, or a free mail account writing for a company, "
						"is a warning."
					),
				},
				{
					"heading": "Pressure is a warning sign",
					"body": (
						"Your account closes today. Pay this invoice within the hour. Real organisations "
						"rarely rush you. The hurry is there to stop you from thinking."
					),
				},
				{
					"heading": "Look before you click or open",
					"body": (
						"Hover over a link to see where it really goes. Do not open an attachment you did "
						"not expect, above all one that asks you to sign in or turn on macros."
					),
				},
				{
					"heading": "Never share a password or code, and report it",
					"body": (
						"Real IT staff never ask for your password or a one time code, by email, chat or "
						"phone. Report anything suspicious to your IT team, even after you clicked. A "
						"fast report protects everyone."
					),
				},
			],
		},
		{
			"activity_type": "Scenario",
			"title": "An invoice from your manager",
			"summary": "Decide what to do with an urgent payment request.",
			"minutes": 3,
			"situation": (
				"At 5:40 pm you get an email from your manager's name, sent from a gmail.com address. It "
				"says: I'm in a meeting. Pay this supplier invoice before 6 pm or we lose the deal. "
				"Don't call, just do it."
			),
			"choices": [
				{
					"text": "Pay it now. It is your manager and the deadline is close.",
					"correct": False,
					"explanation": (
						"A free mail address, a tight deadline and a ban on calling are three signs of "
						"phishing at once."
					),
				},
				{
					"text": "Reply to the email and ask whether it is really them.",
					"correct": False,
					"explanation": "If the address is fake, the reply goes straight to the attacker.",
				},
				{
					"text": "Call your manager on the number you already have, and report the email.",
					"correct": True,
					"explanation": (
						"Checking on a channel you already trust stops the attack, and the report warns "
						"your team."
					),
				},
			],
		},
		{
			"activity_type": "Role-play",
			"title": "A call from IT support",
			"summary": "Hold the line, politely, when a caller asks for your password.",
			"minutes": 6,
			"cast": "tavish",
			"character_role": "Caller from IT support",
			"personality": (
				"Friendly and confident, says he is from the IT team. Says your account will be locked in "
				"ten minutes unless you read out the code sent to your phone. Pushes harder when you hesitate."
			),
			"setting": "Your phone rings at your desk on a busy Monday morning.",
			"learner_task": (
				"Stay polite, do not share any password or code, and offer to call IT back on the number "
				"you already have."
			),
			"opening_line": (
				"Hi, this is Tavish from IT. We've spotted a problem with your account and I need to fix "
				"it before it gets locked. Can you read me the code we just sent to your phone?"
			),
			"exchanges": 4,
			"rubric": [
				{
					"criterion": "Does not share a password or code",
					"good": "Refuses clearly, every time it is asked, without giving any part of it.",
				},
				{
					"criterion": "Checks on a trusted channel",
					"good": "Offers to call IT back on a number they already have, not one the caller gives.",
				},
				{
					"criterion": "Stays calm and polite",
					"good": "Holds the line without being rude, even when the caller pushes.",
				},
				{
					"criterion": "Reports it",
					"good": "Says they will report the call to the IT team.",
				},
			],
			"pass_mark": 70,
		},
		{
			"activity_type": "Check",
			"title": "Phishing check",
			"summary": "Five questions on the signs of phishing.",
			"minutes": 4,
			"questions": [
				{
					"idea": 0,
					"question": "What does a phishing message usually want from you?",
					"options": [
						"A click, a payment or a password",
						"Feedback on a product",
						"Your opinion on a meeting time",
					],
					"answer_index": 0,
					"explanation": "Phishing is after something it can use: access, money or a way in.",
				},
				{
					"idea": 0,
					"question": "Who can a phishing message pretend to be?",
					"options": [
						"Only a bank",
						"Anyone you trust, such as your bank, IT team or manager",
						"Only strangers",
					],
					"answer_index": 1,
					"explanation": "It copies whoever you are most likely to trust and obey.",
				},
				{
					"idea": 1,
					"question": "An email shows the name of your bank. What should you check?",
					"options": [
						"The logo",
						"The full sender address",
						"The font",
					],
					"answer_index": 1,
					"explanation": "The name and the logo can be copied. The full address is harder to fake.",
				},
				{
					"idea": 1,
					"question": "Which sender address is a warning sign for a message from PayPal?",
					"options": [
						"service@paypal.com",
						"service@paypa1.com",
						"Both look fine",
					],
					"answer_index": 1,
					"explanation": "paypa1.com swaps the letter l for the number 1.",
				},
				{
					"idea": 2,
					"question": "A message says your account closes in one hour. What is this?",
					"options": [
						"A helpful reminder",
						"Pressure meant to stop you from thinking",
						"A normal notice",
					],
					"answer_index": 1,
					"explanation": "Urgency is the most common trick in phishing.",
				},
				{
					"idea": 2,
					"question": "Your manager emails: pay this now and don't call me. What do you do?",
					"options": [
						"Pay it, the manager asked",
						"Call your manager on a number you already have",
						"Forward it to a colleague to pay",
					],
					"answer_index": 1,
					"explanation": "A rush plus a ban on checking is a classic sign. Check on a trusted channel.",
				},
				{
					"idea": 3,
					"question": "How can you see where a link really goes before you click?",
					"options": [
						"Read the link text",
						"Hover over it and look at the address that appears",
						"Click it and see",
					],
					"answer_index": 1,
					"explanation": "The text of a link can say anything. The address it points to cannot hide.",
				},
				{
					"idea": 3,
					"question": "An attachment you did not expect asks you to turn on macros. What do you do?",
					"options": [
						"Turn them on to read it",
						"Do not open it, and report it",
						"Forward it to IT and then open it",
					],
					"answer_index": 1,
					"explanation": "Macros in an unexpected file are a common way in for attackers.",
				},
				{
					"idea": 4,
					"question": "Someone from IT asks for the code sent to your phone. What do you do?",
					"options": [
						"Read it out, they are from IT",
						"Refuse, and call IT back on the number you already have",
						"Send it by email instead",
					],
					"answer_index": 1,
					"explanation": "Real IT staff never ask for your password or a one time code.",
				},
				{
					"idea": 4,
					"question": "You clicked a link and then realised it was phishing. What now?",
					"options": [
						"Say nothing and hope it is fine",
						"Report it to your IT team straight away",
						"Delete the email",
					],
					"answer_index": 1,
					"explanation": "A fast report lets IT act before the damage spreads.",
				},
			],
		},
	],
}

# A plain lesson before the ones the plan makes, so the example shows a lesson written by hand too.
INTRO_TITLE = "Why phishing works"
INTRO_BLOCKS = [
	{
		"type": "paragraph",
		"data": {
			"text": (
				"Phishing is the most common way an attack on a team begins. It does not need clever "
				"code. It needs one person to trust one message for a moment."
			)
		},
	},
	{"type": "header", "data": {"text": "Why it works", "level": 2}},
	{
		"type": "list",
		"data": {
			"style": "unordered",
			"items": [
				{"content": "It looks like a name you know and trust.", "items": []},
				{"content": "It arrives when you are busy and in a hurry.", "items": []},
				{"content": "It asks for something small: one click, one code.", "items": []},
			],
		},
	},
	{
		"type": "paragraph",
		"data": {
			"text": (
				"The good news: a few simple habits stop almost all of it. In the next lesson, Lumi "
				"teaches you the five signs to look for."
			)
		},
	},
]

# The course's own rules, as an admin would set them on its Settings tab.
SETTINGS = {
	"key_ideas": 5,
	"check_questions": 5,
	"require_passing_score": 1,
	"passing_score": 80,
	"require_acknowledgement": 1,
}

BATCH_TITLE = "Security awareness cohort"
BATCH_DESCRIPTION = "A team takes the phishing course together, over four weeks."

# Sample learners, each at a different point, so the dashboards have something to show.
# `done` counts the course's lessons they finished, in order; the rest says how it went.
LEARNERS = [
	{
		"email": "anika.rao@example.com",
		"first_name": "Anika",
		"last_name": "Rao",
		"image": "/assets/lms/images/student.jpg",
		"done": "all",
		"scenario": 2,
		"roleplay": 90,
		"quiz": 5,
	},
	{
		"email": "daniel.okafor@example.com",
		"first_name": "Daniel",
		"last_name": "Okafor",
		"image": "/assets/lms/images/student1.jpeg",
		"done": "all",
		"scenario": 2,
		"roleplay": 75,
		"quiz": 4,
	},
	{
		"email": "sofia.marin@example.com",
		"first_name": "Sofia",
		"last_name": "Marin",
		"image": "/assets/lms/images/student2.jpeg",
		"done": 4,
		"scenario": 0,
		"roleplay": 40,
	},
	{
		"email": "kabir.shah@example.com",
		"first_name": "Kabir",
		"last_name": "Shah",
		"done": 1,
		"ideas": 2,
	},
	{"email": "lena.fischer@example.com", "first_name": "Lena", "last_name": "Fischer", "done": 0},
	{"email": "tomas.rivera@example.com", "first_name": "Tomas", "last_name": "Rivera", "done": 0},
]

# What the role-play grader would say, for the learners who did it.
ROLEPLAY_RESULTS = {
	"pass": {
		"feedback": (
			"You never shared the code and you stayed calm when Tavish pushed. Next time, also say you "
			"will report the call to IT."
		),
		"criteria": [
			{
				"criterion": "Does not share a password or code",
				"score": 100,
				"evidence": "I can't share that code",
			},
			{
				"criterion": "Checks on a trusted channel",
				"score": 90,
				"evidence": "I'll call the helpdesk back",
			},
			{"criterion": "Stays calm and polite", "score": 85, "evidence": "Thanks, but I'll check first"},
			{"criterion": "Reports it", "score": 60, "evidence": ""},
		],
	},
	"fail": {
		"feedback": (
			"You were polite, but you read out part of the code when Tavish said your account would be "
			"locked. Refuse every time, then call IT back on the number you already have."
		),
		"criteria": [
			{
				"criterion": "Does not share a password or code",
				"score": 20,
				"evidence": "okay it starts with 48",
			},
			{"criterion": "Checks on a trusted channel", "score": 30, "evidence": ""},
			{"criterion": "Stays calm and polite", "score": 80, "evidence": "Sure, give me a second"},
			{"criterion": "Reports it", "score": 30, "evidence": ""},
		],
		"transcript": [
			{
				"speaker": "Character",
				"text": (
					"Hi, this is Tavish from IT. We've spotted a problem with your account and I need to "
					"fix it before it gets locked. Can you read me the code we just sent to your phone?"
				),
			},
			{"speaker": "Learner", "text": "Oh, which problem? I didn't get any email about it."},
			{
				"speaker": "Character",
				"text": "It's urgent, the lock kicks in at ten. I just need the code and you're done.",
			},
			{"speaker": "Learner", "text": "Sure, give me a second. Okay it starts with 48."},
			{"speaker": "Character", "text": "Great, and the rest?"},
			{"speaker": "Learner", "text": "Hmm, actually let me check with my team first."},
		],
	},
}
