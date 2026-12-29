# Safety rules

These always hold. Most have an automated test.

1. **Never solve or get around a CAPTCHA**, and never disguise the browser.
2. **Never ask for or store a job site password.** You sign in yourself, in the browser window.
3. **Never invent facts.** AI answers must quote your resume or saved answers, and code checks the quote is real. If not, you're asked.
4. **Never guess personal answers** such as graduation date, notice period, work permit, disability, gender, pay or legal declarations. Those questions are never sent to the AI.
5. **Answer truthfully about AI use.** You're asked each time a form raises it.
6. **Never pay a fee.** Postings that ask for one are left out.
7. **Never apply twice.** Each attempt is recorded before it's sent, even if the app then crashes.
8. **Never say "Submitted" without proof** from the site, or from you.
9. **Never automate LinkedIn, Indeed or Glassdoor.**

## Postings are untrusted

Some contain hidden text that tries to steer AI. Sentences like that are removed and flagged, the AI has no tools, its reply must match a fixed format, and ordinary code makes the final decision on dates, fees and eligibility. Links to anything but a normal website are never opened.

## Your computer

- The app only answers your own computer, and only the browser it opened. Other websites can't control it.
- Personal files are ignored by git. A check before each commit refuses resumes, email addresses, phone numbers and keys.
- The app's browser keeps its sign-ins in `data/browser`. **Delete all my data** in Settings removes them too.
