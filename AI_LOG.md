# AI log

Tool used: Claude (chat). Used for: reading the brief, profiling the data, writing and explaining the v0.1 code, writing tests.

## Places the AI was wrong, or I changed what it gave
(Add your own as you go. Only write what really happened to you. Below are the real ones from building v0.1.)

1. **Shell command created a folder literally named `{brasswork,tests,data}`.** The AI used brace expansion that the shell did not expand. Noticed in the `find` listing; folder removed and recreated.
2. **Pointless conditional in `offline.py`.** The AI wrote `sentences(raw[:N] if len(raw) <= N else raw)`, which does the same thing in both branches. Noticed on re-reading the code; simplified to `sentences(raw)`.
3. **Naive "repair" keyword was wrong.** The obvious rule (word "repair" means tag `repair`) disagrees with the staff labels: "I repair old radios" is labelled `electronics` only. Noticed when comparing against `labelled_sample.jsonl`; added an exclusion. The Spanish version (sample S30) is still missed.
