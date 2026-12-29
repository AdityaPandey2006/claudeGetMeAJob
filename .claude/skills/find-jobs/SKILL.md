---
name: find-jobs
description: Find jobs or internships that fit someone's resume, rank them, and help them apply. Use when the person types /find-jobs, attaches a resume, or asks to find, list or apply for jobs or internships.
---

# Find jobs

Do every step with `uv run --no-sync jobpilot ...` from the repo folder. It holds the tested rules for searching, scoring and applying. Speak plainly: the person may not be technical, so don't show commands or JSON.

## 1. Get ready

1. If `.venv` is missing, run `bash scripts/cloud-setup.sh`.
2. Run `jobpilot check`. If a site is blocked, show the person the exact list and steps it prints, and stop there if every site is blocked. A blocked site never means "no jobs found".
3. If they attached a `jobpilot-results-*.zip` from last time, run `jobpilot import FILE`, so they don't apply twice.

## 2. Resume

1. Ask for a PDF or Word resume if there isn't one. Run `jobpilot resume FILE`.
2. Show what was read in a short list. Ask them to correct it, and **always ask whether they're a student and when they graduate**.
3. Save fixes with `jobpilot profile --set '{"graduation_year": 2029, "is_student": true}'`, then run `jobpilot profile --confirm`.

## 3. What they want

Ask in one message. Suggest answers from the resume:

- Internships, jobs or both
- Job titles to search for
- Remote, on-site or either, and which country
- How many (20 if they don't say)
- Dates they're not available, minimum pay, companies to avoid (all optional)
- List them, or help apply too

Save it, with only the parts they answered:

```bash
jobpilot want --set '{"kinds":["internship"],"roles":["software engineer","web developer"],"mode":"remote","country":"in","city":"","count":20,"unavailable":[["2027-06-10","2027-06-30"]],"min_pay":10000,"min_pay_currency":"INR","min_pay_period":"month","avoid":["Acme"]}'
```

`kinds` takes `internship` and `job`. `mode` is `remote`, `onsite` or `either`. `country` is a two-letter code, or empty for anywhere.

## 4. Search

Run `jobpilot find` with a 10 minute timeout. It can take several minutes. Then show a table with rank, job and company, fit, pay, deadline, warnings, things to check first, and link.

- Repeat its message honestly. If fewer were found than asked, say why and offer the ways to widen the search that it lists. Never add jobs of your own.
- If it paused at a usage limit, say that progress is saved and running it again carries on.
- `jobpilot results --excluded` lists what was left out and why.

## 5. Apply, only if they asked

One job at a time, with `jobpilot apply ID`:

- **It lists form answers:** ask the person anything marked NEEDS AN ANSWER, save each with `jobpilot answer "QUESTION" "ANSWER"`, and run it again. Then show **every** answer and ask whether to send. Only after a clear yes to this job, run the `--send CODE` command it printed.
- **It writes an email draft:** show the text. They send it themselves. Afterwards run `jobpilot status ID sent`, and remind them to look for a bounced email.
- **It needs a sign-in or a human check:** give the link and the ready-to-paste answers. Never try to get past a sign-in or CAPTCHA, and never ask for a password.
- **A site is blocked:** pass on the exact site names to allow.

Say "submitted" only when the command does. If it says "Not confirmed", tell them to check their email, and don't try again.

## 6. Finish, every time

Run `jobpilot export`, give the person the file to download, and explain that this machine is temporary: next time they should attach the file so nothing is applied for twice. Never commit or push it, or any other personal file.
