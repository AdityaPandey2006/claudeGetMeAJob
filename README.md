# JobPilot

Upload your resume, say what you want, and get a ranked list of jobs or internships that really fit, with links, pay, deadlines and warnings. It can also help you apply.

It runs on **your own** Claude Code or Codex sign-in. There's no API key to buy, no account to create and no tracking.

![A ranked list of internships with fit scores, pay, deadlines and warnings](docs/results.png)

## Choose how to run it

| | **In the cloud** | **On your computer** |
|---|---|---|
| Best for | Trying it with nothing to install | The full app, and applying |
| You need | A Claude plan with Claude Code on the web, and a GitHub account | Claude Code or Codex, signed in |
| You use | Chat | A web page |
| Forms that need a sign-in or CAPTCHA | You get the link and answers to paste | You do that step, and the app fills in the rest |
| Keeps your files | No, so download them at the end | Yes |

### On your computer

1. Install [Git](https://git-scm.com/downloads), and [Claude Code](https://code.claude.com) or [Codex](https://developers.openai.com/codex). Sign in to whichever you use.
2. Run this in a terminal:
   ```bash
   git clone https://github.com/AdityaPandey2006/claudeGetMeAJob
   cd claudeGetMeAJob
   ./start.sh
   ```
   On Windows, run `start.bat` instead of `./start.sh`.
3. A page opens in your browser. Upload your resume and follow the steps.

With neither Claude nor Codex, you still get a basic list matched by keywords.

### In the cloud

1. Open [claude.ai/code](https://claude.ai/code?repositories=AdityaPandey2006/claudeGetMeAJob&prompt=%2Ffind-jobs) and connect GitHub if it asks.
2. [Allow the job sites](docs/cloud.md#allow-the-job-sites) in your environment's settings. They're blocked until you do.
3. Attach your resume and send `/find-jobs`.

## List or apply

- **List them for me** gives you a ranked table, with a CSV download.
- **Help me apply** also fills in forms and drafts emails. You see every answer, and nothing is sent until you click.

**No tool can apply to everything.** Many sites need you to sign in or prove you're human, and JobPilot never tries to get around that. LinkedIn and Indeed don't allow automation, so you apply there yourself. It only says "Submitted" when the site confirms it.

## Where your data goes

Your resume and the job postings go to Claude or Codex to be compared, and applications go to the employers you approve. Everything else stays in the `data` folder on your computer, which Settings can delete.

## More

[Cloud guide](docs/cloud.md) | [Using the app](docs/guide.md) | [Safety rules](docs/safety.md) | [Related projects](CREDITS.md) | MIT licence
