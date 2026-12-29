# Running in the cloud

This uses Claude Code on the web: your own Claude account and a temporary computer. It's available on Pro, Max, Ultra and Team plans, and on Enterprise seats that include Claude Code. You can start from this repo directly, without making a copy of it.

## Allow the job sites

New environments can only reach common developer sites, so job sites are blocked until you allow them.

1. On [claude.ai/code](https://claude.ai/code), open the environment menu near the message box and edit your environment.
2. Set **Network access** to **Limited**, and keep **Allow package managers** ticked.
3. Paste these into **Allowed domains**:
   ```text
   freehire.me
   apis.indeed.com
   www.naukri.com
   cdn.playwright.dev
   ```
   The last one downloads the browser that fills in forms. Leave it out if you only want a list.
4. Save, then start a new session.

To apply through an employer's form, that employer's site has to be allowed too. JobPilot tells you exactly which ones.

## Start

Attach your resume (PDF or Word) and send `/find-jobs`. Claude asks what you want, searches, and shows a ranked list. The first message takes a minute or two longer while things are installed.

To make later sessions start faster, you can paste this into the environment's **Setup script** box:

```bash
f=$(find / -path '*/scripts/cloud-setup.sh' -not -path '/proc/*' -print -quit 2>/dev/null); [ -n "$f" ] && bash "$f" || true
```

## Before you leave

**The cloud computer is temporary.** Download the results file Claude gives you at the end. Next time, attach it with your resume so you don't apply to the same job twice.

Never ask Claude to commit or push your resume or results. Copies of a public repo are public too.

## If something goes wrong

| What you see | What to do |
|---|---|
| Sites are blocked | Check the list above, save, and start a **new** session |
| Packages didn't install | Tick **Allow package managers** |
| A usage limit | Wait for it to reset and search again. It carries on where it stopped |
| The form browser isn't installed | Allow `cdn.playwright.dev`, or apply using the links |
