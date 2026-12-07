# AI log

**Tool used:** Claude (chat). **Used for:** reading the brief and data dictionary, profiling the data, writing and explaining the code (loader, rules, offline drafter, model drafter, evaluation script, review app, tests), the git workflow commands, and drafting the docs. I ran every command myself and read the results.

## Places the AI was wrong, or where I changed what it gave
1. **HTTPS failed on my Mac (`CERTIFICATE_VERIFY_FAILED`).** The model-calling code used Python's `urllib` and assumed certificates were available. My Python from python.org had none installed. Noticed from the traceback on the first real run. Fix: use `certifi`, and treat this error as permanent so the run does not retry 205 times.
2. **Groq answered `HTTP 403 error code: 1010` for every draft.** The code sent Python's default `User-Agent`, which Groq's Cloudflare layer blocks. Noticed because all 205 drafts were `offline-fallback` and I printed the stored reason. Fix: send our own `User-Agent`.
3. **The AI suggested `llama-3.3-70b-versatile`, which returned 404 for my key.** It had misread Groq's model page (that model was marked for enterprise access). Noticed from the 404 message. I listed the models my key could use with the `/models` endpoint and switched to `openai/gpt-oss-20b`.
4. **The first retry logic waited silently on HTTP 429 and looked frozen.** I pressed Ctrl+C during a wait. Fix: honour `Retry-After`, print progress, and stop early on a used-up daily quota.
5. **The first prompt had no tag definitions.** The first evaluation gave about 57-60% exact tag matches, below the keyword baseline (97%), mostly because the model did not know the staff member tags "fix gadgets" as `repair`. I added a tag guide. I know this makes the later score optimistic, since I looked at the same 30 samples, and I say so in `DESIGN.md` and `eval.md`.
6. **A fuzz test found a crash path.** I corrupted a copy of the data (wrong types, missing fields). The offline drafter failed when `experience` was a number or list. Fix: treat non-text fields as empty, with a unit test.
7. **My design change: what the model sees.** The first plan sent the whole free-text fields. I changed it so sentences flagged as instructions or as health or personal information are withheld from the prompt, because injection attempts and health disclosures must not depend on the model behaving well.
