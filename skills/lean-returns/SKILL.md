---
name: lean-returns
description: Keep tool results and replies small by writing raw data to disk and returning summaries under 20 KB. Use whenever a command, script, fetch or query could return more than a screenful, and before pasting any JSON, CSV or log into a reply.
---
# Lean returns

Context is the scarcest resource in an agent session. Large raw output crowds out the task,
raises cost and buries the one number that mattered.

## Rules
1. Raw data goes to a file. Redirect big output: `python3 script.py > out/result.json`.
2. Look at shape, not bulk: header plus 5 rows (`head -n 6 file.csv`), `wc -l`, a count by key.
3. Replies and tool returns stay under 20 KB, and a reply to a human under 2,000 characters.
4. Name the file path and the key counts instead of pasting rows.
5. When a tool can only return everything, write a script that saves the result and prints a summary.

## Patterns
- Count and group with a script that prints one line per group, capped at 20 groups.
- For logs: print the last 40 lines and the number of error lines, not the whole log.
- For JSON APIs: save the body, print `len(items)`, the keys of item 0 and any error field.

## Self check before replying
- Would this reply still be useful if the person only read the first three lines?
- Is anything in it a copy of data that already exists on disk? Replace it with the path.
