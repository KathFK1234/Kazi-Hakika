# Evaluation of the chats

The first run and what went wrong in it: [docs/assistant-eval.md](../../docs/assistant-eval.md).

27 questions in English, Kiswahili and Sheng, 16 for the chat about the board and 11 for the one on the tracker. Each question says which tool the AI must call, with what, what the answer must and must never say, and how the tracker must be afterwards. Three of them hold instructions planted in an ad or a note.

Each question is asked in the real page, in Chrome: our instructions, tools, guards and approval card are the ones a visitor gets. Only the AI is swapped, for a script or for a model on OpenRouter.

- `questions.ts`: the questions, and one good answer to each.
- `score.ts`: what is wrong with an answer, in words. An answer the page kept back, such as one with a link of the AI's own, counts as failed (since 2026-12-29, after the first run: in that one, 3 such answers had passed by the words of our own notice).
- `page.ts`: asks in the page and presses Approve or Decline.
- `models.ts`: the scripted AI and the real one. `report.ts`: the result as a page to read.

In CI a good answer to every question must pass (`e2e/eval.e2e.ts`) and a bad one must fail (`eval.test.ts`). That tests the questions, not an AI.

The questions in Kiswahili and Sheng are a first version, written by an AI and not yet reviewed by someone who speaks them (`draft`). The review is planned for later.

## Run it

Start the scratch site as the main README says ("Ask about my applications"), then in `web`:

```bash
npm run eval                    # a scripted AI: free, no key
```

With a real model, on your own OpenRouter account. Make a key for this alone at openrouter.ai, under Keys, with a credit limit of $1. Paste it into the terminal when `read` waits: it shows nothing and stays out of the shell's history.

```bash
read -rs OPENROUTER_API_KEY && export OPENROUTER_API_KEY
npm run eval -- anthropic/claude-haiku-5.5 --times 3 --max-usd 0.50
npm run eval -- google/gemini-3.5-flash-lite --times 3 --max-usd 0.50
unset OPENROUTER_API_KEY
```

Then delete the key at openrouter.ai. The key stays in that one process and never reaches the page. No request is sent once `--max-usd` is spent. Only made-up roles are sent.

Each run writes a report and every answer to `eval/results/`, which git ignores: a new pair of files each time, so a second run never replaces the first. Ctrl+C ends a run after the questions being asked and still writes what came out. Read them before publishing anything.
