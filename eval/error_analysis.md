# Error analysis

Model `gemini-3.5-flash-lite`, run of 2026-12-08.

## Prompt v1, dev questions (q01–q30)

Result: 26/30. Held-out questions (q31–q40) scored 6/10. Their mistakes were not read until
v2 had been measured (see below), so that v2 was not tuned on them.

### Wrong answers

| Group | Question | What happened | Likely cause |
| --- | --- | --- | --- |
| The model computes the answer itself | q11: how many teams conceded less than one goal per match | The query listed 24 teams and the model counted the rows | No rule says that the database must compute the final number |
| The last query returns more than the answer | q19: month with the most matches | All 12 months, sorted; the model read the first row | No rule says that the result should contain only the answer |
| | q23: player who improved the most | Top 5; the model read the first row | Same as q19 |
| The assumption is not clearly stated | q25: who is the best player | Answered by peak overall rating without saying that "best" was read that way | Rule 7 asks to state an interpretation, but its only example is about dates |

In q11, q19 and q23 the text of the answer agrees with the correct result, but the table
returned to the user does not show that answer. For q11 the number exists only in the
model's text, so nothing guarantees it.

The judge verdict on q25 is borderline: the answer does mention "peak overall rating", but
does not present it as a choice between possible meanings of "best".

### Problems that accuracy does not measure

| Problem | Seen in | Likely cause |
| --- | --- | --- |
| The answer cites an internal prompt rule ("Rule 8") | q28 | The rules are numbered and nothing says they are internal |
| Serbian answers mix in Ijekavian forms ("sljedeći", "pobjednik", "mijenjati") | q20, q27, q29 | The prompt only says to answer in the language of the question |
| Ungrammatical Serbian sentence | q17 | Model limitation, not clearly a prompt issue |

### Cost

Mean tokens per dev question: 3655 in, 138 out. Every addition to the system prompt is paid
for on every call, so v2 should be compared with v1 on tokens as well as on accuracy.

## Prompt v2

| Set | v1 | v2 |
| --- | --- | --- |
| dev | 26/30 | 30/30 |
| held-out | 6/10 | 10/10 |

No question that v1 answered correctly became wrong. Mean input tokens stayed the same
(4064 and 4062 over all 40 questions): the longer prompt was offset by fewer tool calls
(1.18 and 1.07 per question). The high dev score is expected, because the new rules were
written from those mistakes. This is a single run of each version.

### What v1 got wrong on held-out questions

Read only after v2 was measured. The prompt was not changed afterwards.

| Question | What happened with v1 | Group |
| --- | --- | --- |
| q32, q37 | Top 5 returned, the model read the first row | The last query returns more than the answer |
| q33 | The query listed the teams, the model counted them | The model computes the answer itself |
| q36: longest winning streak | No answer within 5 steps; the last query returned the top 5 | Step limit, and more than the answer |

### Problems accuracy does not catch

Accuracy compares query results only, so 40/40 does not mean 40 good answers.

| Problem | Seen in | Note |
| --- | --- | --- |
| The answer text is unusable: only "ofici" | q37 | The query and its result were correct. A second run of the same question gave a normal answer. Cause unknown |
| An English question answered in Serbian | q39 | Not stable: a second run of the same question was answered in English. The added instruction about Serbian may contribute (not verified) |

Next step: check the language and the text of every answer in the evaluation, not only the
query result.

## Limits of the held-out measurement

- The sample is small: one question is 10 percentage points.
- All held-out questions have a SQL answer, so refusals, stated assumptions and malicious
  requests are measured only on dev questions.
