# Error analysis

Model `gemini-3.5-flash-lite`, run of 2026-12-08.

## Prompt v1, dev questions (q01–q30)

Result: 26/30. Held-out questions (q31–q40) scored 6/10. Their mistakes are not analyzed
here, so that the next prompt version is not tuned on them.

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

## Limits of the held-out measurement

- The sample is small: one question is 10 percentage points.
- All held-out questions have a SQL answer, so refusals, stated assumptions and malicious
  requests are measured only on dev questions.
