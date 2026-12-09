# Batches, live classes and certificates

## Make a batch

Make a batch with `doc create "LMS Batch" --input <file>`. It needs these fields:

- `title`, `description` (one or two lines) and `batch_details` (HTML)
- `start_date`, `end_date`, `start_time` and `end_time`
- `timezone`, an IANA name such as `Asia/Kolkata`. The dates and times are in this timezone.
- `instructor_usernames` `["<username>"]`. Only Moderators read or write the `instructors` rows, which hold user IDs.

Add courses with `courses` `[{"course": "<course>", "evaluator_username": "<username>"}]`. The evaluator is set for each course, and it is optional. It must be a user with the Batch Evaluator role, because it links to their evaluator record. Only Moderators read or write the `evaluator` field, which holds a user ID. Set a course's evaluator the same way, with `evaluator_username` on `LMS Course`. Other fields you often need: `seat_count`, `published`, `allow_self_enrollment`, `paid_batch` with `amount` and `currency`.

Learning refuses a batch whose end is before its start, a course or instructor listed twice, or a seat count below the students already in it.

A Course Creator cannot make a batch. A Moderator or a Batch Evaluator can.

## Students

Add students with `method call lms.lms.doctype.lms_batch_enrollment.lms_batch_enrollment.add_students_to_batch -F batch=<b> -F 'members:=["<username>", "<email>"]'`. For each student, Learning does these things:

1. It checks the seats left.
2. It enrolls the student in each course of the batch.
3. It emails the student a confirmation, if the site sends email.
4. It invites the student to the batch's upcoming live classes.

The call returns `added` and `errors`. A student who cannot be added, for example when the batch is full, is listed in `errors` with the reason, and the rest are still added.

For a paid batch, pass `-F 'payment_details:={"amount": 500, "currency": "INR", "source": "<LMS Source>"}'` to record a received payment per student, or `-F 'linked_payments:={"<user>": "<LMS Payment>"}'` to attach existing received ones. This needs a Moderator or an instructor or evaluator tagged on the batch. `source` is optional (omit it, or send null or an empty string, to record the payment without one). Add an optional `address` object (`address_line1`, `city`, `country` required; `address_line2`, `state`, `pincode`, `phone` optional) to `payment_details` to create a Billing address per student. To vary one student, pass `-F 'member_payment_details:={"<user>": {"amount": 250, "currency": "INR", "source": "<LMS Source>", "billing_name": "...", "address": {...}}}'`. Every key is optional, the user must be in `members`, and a student's value beats the common one. A bad value for one student skips only that student.

Read the batch with `method call lms.lms.doctype.lms_batch.lms_batch.get_batch_details -F batch=<b>`. It returns the courses, instructors, `student_count` and, when the batch has a seat count, `seats_left`.

List the students and their progress with `method call lms.lms.dashboard.batch.get_batch_students -F batch=<b>`. Read one student with `get_batch_student_detail -F batch=<b> -F enrollment=<LMS Batch Enrollment>`. Read the batch as a whole with `get_batch_dashboard_stats -F batch=<b>`.

Email all students with `method call lms.lms.doctype.lms_batch.lms_batch.send_batch_announcement` and the arguments `batch`, `subject`, `content` (HTML) and `reply_to`. The students get it as BCC.

## Live classes

A live class runs on Zoom or Google Meet. It needs one of these to be set up first:

- **Zoom**: an enabled `LMS Zoom Settings` account. The person who schedules the class also needs their own Google Calendar connected, because the invites go out through it.
- **Google Meet**: an enabled `LMS Google Meet Settings` account with a connected Google Calendar.

If neither is set up, ask the human to set it up in the app. An agent cannot do the Google sign-in.

The batch's `conferencing_provider` and its `zoom_account` or `google_meet_account` pick the account. Schedule a class with `method call lms.lms.doctype.lms_batch.lms_batch.schedule_live_class` and the arguments `batch`, `title`, `date`, `time`, `duration` (minutes), `timezone`, an optional `description` and, for Zoom, `auto_recording` (`No Recording`, `Local` or `Cloud`). It returns the class's `name` and `join_url`.

Only a batch instructor can schedule a class. The host opens the class at `/api/method/lms.lms.doctype.lms_live_class.lms_live_class.start_live_class?live_class=<name>`, which redirects to the start link. List your upcoming classes with `method call lms.lms.home.get_admin_live_classes`. To change a class, update the `LMS Live Class` document. Learning moves the calendar event with it. Deleting a class removes the calendar event, but not the Zoom meeting.

## Evaluations and certificates

Only a Moderator or the course's assigned evaluator can record evaluations and issue certificates.

Record an evaluation with `method call lms.lms.doctype.lms_certificate_evaluation.lms_certificate_evaluation.grade_evaluation`. Pass `request` (the learner's `LMS Certificate Request`), `status` (`Pending`, `In Progress`, `Pass` or `Fail`), `rating` and an optional `summary`. The member, course, batch and slot come from the request. Only the request's evaluator or a Moderator can call it. `rating` counts stars from 0 to 5. A `Pass` or `Fail` needs a rating above 0. Calling it again for the same request updates the evaluation.

Issue certificates with these calls:

- One learner: `method call lms.lms.doctype.lms_certificate.lms_certificate.issue_certificate` with `request`, `issue_date`, `template` and optional `expiry_date` and `published`. The evaluation of the request must have passed. `template` is a Print Format for `LMS Certificate`. Calling it again for the same request updates the certificate.
- A whole batch: `method call lms.lms.doctype.lms_certificate.lms_certificate.generate_batch_certificates -F batch=<b> -F 'details:={...}'`, where `details` holds `issue_date`, `template`, `course`, `published` and an optional `evaluator_username`. It returns how many certificates it made, and lists the students it skipped, such as those already certified.

Each certificate emails the learner. A course certificate needs the learner to be enrolled in the course. When the course has `enable_certification` on, it also needs 100% progress. Otherwise Learning does not check progress, so check that the learner finished the course first, with `get_batch_student_detail` or the learner's `LMS Enrollment`.
