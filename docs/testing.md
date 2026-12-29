# What has been tested

Last checked on 29 December 2026, on Linux (Ubuntu, Python 3.12).

| Area | How it was checked |
|---|---|
| Searching freehire.me, Indeed and Naukri | Live searches |
| LinkedIn search | Not tested. It's off by default |
| Claude Code (2.1.358) and Codex (0.180.0) | Live, with a made-up resume and postings, including one written to trick the AI |
| Reading real Greenhouse, Lever and Ashby forms | Live, read only |
| Choosing from Greenhouse dropdowns | Live, with sending blocked |
| Submitting, errors, CAPTCHAs, sign-in pages, automatic mode | Automated tests on a fake employer website. **No test application was sent to a real employer** |
| Starting from a fresh copy | `start.sh` on Linux |
| The 15 related projects | Every listed version exists. Two skill packs were installed and removed. None of the full web apps were started |
| Windows and macOS | **Not tested by hand.** GitHub runs the automated tests on both |
| A cloud session | **Not tested yet.** The steps follow Claude's documentation |

## Known limits

- Forms with several pages are filled in one page at a time.
- Some sites draw their own Yes/No buttons that can't be read. The site then reports a missing answer, and the application is marked "Not submitted".
- Google often refuses sign-ins inside an app-controlled browser. Use the site's own sign-in, or apply in your normal browser.

## Running the tests

```bash
uv sync
uv run playwright install chromium
uv run pytest -n 4
```
