# Members and roles

## Members

These calls need the Moderator role, except `search_users_by_role`, which an LMS Instructor or LMS Evaluator can also call.

| Task | Call |
|---|---|
| Find members | `method call lms.lms.users.members.get_members -F search=<text> -F role=<role or All>`. It returns 13 at a time. Pass `start` for the next page, or `limit_page_length` for a bigger page. |
| Find people to make instructors | `method call lms.lms.users.people_search.search_users_by_role -F txt=<name or username> -F 'roles:=["LMS Instructor", "Moderator"]'`. Each `value` is a username. |
| Add a member | `method call lms.lms.users.members.add_member -F email=<e> -F first_name=<n> -F last_name=<n>` |
| Change a profile | `method call lms.lms.users.members.update_member -F member=<user> -F 'profile:={"bio": "..."}'` |
| Remove a member | `method call lms.lms.users.members.delete_member -F user=<user>` |

A new member gets the LMS Student role and nothing else. Give other roles with `set_member_roles`. Ask the human before you remove a member, because it deletes their user.

## Roles

Learning has four roles. A Moderator reads a user's Learning roles with `method call lms.lms.users.members.get_member -F member=<user>`. Set them with `method call lms.lms.users.members.set_member_roles -F member=<user> -F 'roles:=["LMS Student", "Moderator"]'`. It returns the roles they now hold. Send the full list: any Learning role left out is taken away. It changes all of them or none.

| Role | What it allows |
|---|---|
| Moderator | Everything in Learning: all courses, batches, members and roles. |
| LMS Instructor | Make courses, programs, batches, coupons, assessments and live classes, and add students to batches. Edit only the courses and batches where they are an owner or Editor. Cannot publish or set prices: only a Moderator can. |
| LMS Evaluator | Grade submissions, record evaluations and issue certificates for the courses and batches where they are a Grader. Make quizzes, assignments and programming exercises, and edit their own. Add assessments to, and remove them from, the batches where they are a Grader, with `lms.lms.batches.assessments.add_batch_assessments` and `remove_batch_assessments`. Only an Evaluator or a Moderator runs a live evaluation. Keep their own evaluation schedule, which giving the role creates. Removing the role keeps the schedule, but learners can no longer book it. Cannot make or edit batches, and cannot place assessments in courses. |
| LMS Student | Every new user has it. Read published content and enroll themselves. |

An instructor on a course can edit that course whatever their role is.
