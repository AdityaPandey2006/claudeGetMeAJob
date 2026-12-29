# Using the app

## Results

| Column | Meaning |
|---|---|
| Fit | 0 to 100. Only jobs at 60 or more are listed (35 with basic matching, which only counts keywords) |
| Before you apply | Warnings in red, and things the posting doesn't make clear |
| Status | What happened to your application |

Open **postings left out, and why** at the bottom to see what was dropped. Postings are left out if they're closed, clash with your dates, ask for a fee, rule you out, or aren't really remote or really an internship.

If you get fewer than you asked for, that's all there was. Add job titles, or loosen a filter.

## Applying

1. Choose **Apply** on a job, then **Open the application page**. A separate browser window opens.
2. If the site needs a sign-in, a CAPTCHA or a click on Apply, do that in the window. Then choose **Read the form**.
3. Check every answer. Anything with a red line needs you. Your answers are remembered.
4. Choose **Fill in and send**. If there's a CAPTCHA, choose **Fill in only**, press Submit yourself, then **I pressed Submit**.

Jobs from freehire.me open on its page first, because its rules don't allow automatic use of its Apply links. Click Apply there yourself.

| Status | Meaning |
|---|---|
| Submitted | The site confirmed it, or you told us |
| Not confirmed | It may have arrived. Check your email before trying again |
| Not submitted | The site showed an error. You can try again |
| Sent | You sent the email. It could still bounce |
| Draft ready, Needs you | Waiting for you |

### Automatic sending

This is off until you turn it on in Settings. It sends at most 10 a day unless you change that, and leaves anything with a sign-in, a CAPTCHA or a question it can't answer truthfully for you.

## The same thing from a terminal

`uv run jobpilot --help` lists every command. The web page and the cloud version use the same code.

## Related tools

The Tools page can download 15 related projects from their own source, at fixed versions. Downloading runs nothing inside them. Skill packs can be added to Claude Code without replacing your own skills, and Remove takes out exactly what was added. The five full web apps need their own setup, and we haven't tested them.

## Job data

freehire.me is free for personal, non-commercial use. If you build a product or a paid service on this, you need [one of its plans](https://freehire.me/pricing).

## What has been tested

See [testing.md](testing.md).
