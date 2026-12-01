# A real-browser sign-in test in CI (design)

**Status:** decided by the user on 2026-11-30 (section 7): before v0.1.0 if a day is free; nothing is built. It follows the first
outing's blocker (issues #15 and #18 of that run's log; fixed in DR-307): every pairing code typed on the
connector's sign-in page got a bare 403, because the form was served with `Referrer-Policy: no-referrer`, under
which a browser posts it with `Origin: null`, and the connector's guard refuses that origin. Every test passed,
because the tests set `Origin` by hand to the value a browser does not send. Recorded in `docs/decisions.md` as
DR-313. It names no private system and holds no personal data.

## 1. What the tests missed, and the rule

The connector's tests are thorough about what the connector does with a request, and they write the request
themselves (`connector/tests/conftest.py`'s `authorize`, `sign_in`): headers, body and order are the test's. A
browser decides some of those itself, from the page that sends them: the `Origin` of a form's post (from the
page's referrer policy), whether a `meta refresh` is followed, which cookies and headers go with a navigation,
what `Sec-Fetch-*` says. DR-307 added a test that works out a browser's `Origin` by the Fetch standard's rule, which
holds that one rule. It cannot hold the next one nobody thought to write down.

**The rule this adds**: the sign-in is also driven by real browsers, from the first `GET /authorize` to the
callback's code, against the connector as its tests run it, in CI on every pull request. Every header the browser
sends is the browser's.

## 2. The test

**Tool: Playwright for Python** (pinned, in a requirements file of its own). It drives Chromium and Firefox from
the same test with one API, runs headless on Linux, and runs in-process beside `pytest`'s fixtures, so the test
reuses the connector's own test setup rather than a second one.

**Setup: the connector's own fixture, unchanged.** `conftest.Running` already serves the connector in this
process, with uvicorn, on a free port on 127.0.0.1, before a fake gateway link that holds the sign-in window, the
pairing code and the consent cards. The browser test opens that address. Nothing runs in Docker, and no model, no
store and no network beyond loopback is needed.

**`connector/tests/test_browser_sign_in.py`**, marked `browser`, one test per browser (`chromium`, then `firefox`,
by `pytest.mark.parametrize`):

1. Open the sign-in window on the fake link (as the user's **Open sign-ins** does) and make a PKCE pair.
2. **The browser opens `/authorize`** with the test client's query and no pairing code, as claude.ai's first
   request is. The pairing form is shown.
3. **The browser types the pairing code and presses the form's button.** The test records the request the browser
   sends (`page.on("request")`) and asserts its `Origin` is the connector's own address and its `Sec-Fetch-Site`
   is `same-origin`: the browser's own values, never set by the test.
4. The browser lands on the waiting page; the test finds the card the fake link raised and checks the page shows
   its code (as the user compares it on Approvals), then approves it on the fake link.
5. **The browser follows the waiting page's own `meta refresh`** (no reload by the test) to the client's callback,
   which the test serves with Playwright's `page.route` (the browser never leaves 127.0.0.1). The callback's query
   carries a code and the `state` sent.
6. The test exchanges the code at `/token` (with `httpx`, as a client's server would) and lists the tools with the
   token, as `sign_in` does today.

**Three more, each in both browsers:**

- **The regression it exists for**: with the form's policy set back to `no-referrer` (the test patches the one
  header), the browser's post carries `Origin: null` and gets the bare 403. This is the proof the test would have
  caught #15; if a browser ever stops sending `null` there, the test says so rather than passing silently.
- **A wrong code**: the browser types a wrong code and sees "That code did not match"; five close the window.
- **Sign-ins shut**: with the window shut, the browser sees the connector's page saying sign-ins are not open, and
  no card is raised.

**What it does not cover**, and why: claude.ai's own client (an outside service; the test client's shape follows
the connector's own conformance clients); Funnel's TLS and Tailscale (Docker and an account); the page's
Approvals, which the fake link stands in for. The mock AI's page (`docs/designs/mock-ai-page.md`) and the Ark's page
can join the same job later (section 6).

## 3. Where it runs, and what it costs

**A job of its own in `.github/workflows/ci.yml`**, `browser`, beside `tests`, `page`, `scan` and `linux`:

```yaml
  browser:
    name: The sign-in in real browsers (Chromium, Firefox)
    runs-on: ubuntu-latest
    timeout-minutes: 15
    steps:
      # checkout and setup-python as the tests job, pinned by commit
      - name: The connector's requirements and Playwright (pinned)
        run: |
          python -m pip install --require-hashes -r requirements.lock
          python -m pip install -r requirements-dev.txt -r requirements-browser.txt
      # the browsers, cached by Playwright's version: ~/.cache/ms-playwright
      - run: python -m playwright install --with-deps chromium firefox
      - run: python -m pytest connector/tests -m browser -q -p no:cacheprovider
```

- **Why its own job**: a browser download that fails, or a browser that changes, is told apart from the Python
  tests at a glance, and the `tests` job (`-m "not docker and not model and not browser"`) gets no slower. It runs
  in parallel with the others, so the pull request's wall time does not grow (the `linux` job, with its 75-minute
  limit, stays the longest).
- **Its time**: installing the requirements about a minute; the two browsers and their system libraries about a
  minute and a half the first time, under a minute from the cache; the tests under a minute. About **3 to 4
  minutes** a run.
- **Its cost**: GitHub's standard Linux runners are free for a public repository, which this one becomes with
  v0.1.0. While the repository is private, a run counts against the account's included minutes: about 4 minutes
  for each push or pull request, added to what the other four jobs use (to be measured once billing lets CI run).
- **Its supply chain**: Playwright is pinned in `requirements-browser.txt`, which pip-audit and Trivy read with the
  other requirement files (DR-73); `playwright install` downloads browser builds that the pinned Playwright names,
  from Playwright's own download host, checked by Playwright. The job holds no secret, and its token is read-only
  (the workflow's `permissions: contents: read` covers it).
- **Locally**: the `browser` marker is skipped, saying why, when Playwright or its browsers are not installed, as
  `docker` is without Docker. CONTRIBUTING.md gains one line for those who want it:
  `pip install -r requirements-browser.txt` then `python -m playwright install chromium firefox`. It needs no
  administrator rights on Windows; `--with-deps` is for Linux CI only.

## 4. Why both browsers, in that order

Chromium first: it is what Edge and Chrome are, the browsers the first outing and most users have, and the one that
showed #15. Firefox second, in the same job and the same test: its form submission, `meta refresh` and `Origin`
rules are its own implementation, so a fix that only suits Chromium shows up. WebKit (Safari) is left out: on Linux
it is Playwright's own build, not Safari, and a failure there would say little about the iPhone the page is used
on; the page's own tests cover its layout.

## 5. What else changes

- `pyproject.toml` (or `pytest.ini`): the `browser` marker registered, so a typo fails.
- `requirements-browser.txt` (new): Playwright alone, pinned.
- `.github/workflows/ci.yml`: the job above; the `tests` job's marker expression gains `and not browser`.
- `CONTRIBUTING.md`, "Running the tests" and "CI": the marker and the job, in the file's own words.
- `docs/security-testing.md`: one line, that the sign-in is tested in real browsers and why (DR-307).
- `docs/decisions.md`: the DR for the build, with the job's measured time.

## 6. Later, in the same job

- **The mock AI's page**, once built: opened with its key, signed in through the connector's form, a step sent
  and asked again, a planted `<script>` in an answer shown as text (that design's section 7).
- **The Ark's page's writes**: its writes are `fetch()` calls with its own header (`X-Ark-Request: page`), whose
  `Origin` a browser sends whatever the page's referrer policy, since a `fetch()` is a request in `cors` mode,
  unlike a form's post (a navigation); that is why the page's writes worked on the first outing while the pairing
  form did not. A browser test of one write (add an errand in the demo page, in-process with the stand-in gateway)
  would hold that, and answers write-up PR 1's follow-up about `web/server.py`'s `no-referrer`.

## 7. The user's decisions

| # | Question | Options | Recommendation |
|---|---|---|---|
| B1 | Which browsers | (a) Chromium and Firefox; (b) Chromium alone; (c) all three with WebKit | **(a)**: section 4 |
| B2 | Where it runs | (a) a `browser` job of its own; (b) inside the `tests` job | **(a)**: section 3 |
| B3 | Before or after v0.1.0 | (a) before, as a guard on the sign-in the tour depends on; (b) after | **(a)** if a day is free this week, as it is small (one test file, one job, about 250 lines); otherwise first after the tag, since DR-307's own test already holds the one rule that broke |

**Decided** (the user, 2026-11-30): B3 (a), built before v0.1.0 if a day is free this week, otherwise first after the tag. B1 and B2 were not asked: their recommendations (Chromium and Firefox; a `browser` job of its own) stand unless the user says otherwise.
