# AI log

Tool used: Claude (chat). Used for: reading the brief, profiling the data, writing and explaining the v0.1 code, writing tests.

## Places the AI was wrong, or I changed what it gave
(Add your own as you go. Only write what really happened to you. Below are the real ones from building v0.1.)

1. **Shell command created a folder literally named `{brasswork,tests,data}`.** The AI used brace expansion that the shell did not expand. Noticed in the `find` listing; folder removed and recreated.
2. **Pointless conditional in `offline.py`.** The AI wrote `sentences(raw[:N] if len(raw) <= N else raw)`, which does the same thing in both branches. Noticed on re-reading the code; simplified to `sentences(raw)`.
3. **Naive "repair" keyword was wrong.** The obvious rule (word "repair" means tag `repair`) disagrees with the staff labels: "I repair old radios" is labelled `electronics` only. Noticed when comparing against `labelled_sample.jsonl`; added an exclusion. The Spanish version (sample S30) is still missed.
4. **Tests took 30 seconds.** The first version of the model tests waited through real retry delays when the fake server returned errors. Noticed from the test runtime. Retries became a setting (`Settings.retries`) and the failure tests use zero retries (now about 3 seconds).
5. **Leftover no-op code in `llm.py`.** The first draft of `validate_and_merge` had an unused variable and a `for t in tags: pass` loop. Noticed when re-reading the function before committing; removed.
6. **Design choice I changed: what the model sees.** The first plan sent the whole free-text fields. I changed it so sentences flagged as instructions or health information are withheld from the prompt, because a prompt-injection attempt or a health disclosure should never depend on the model behaving well.
