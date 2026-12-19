---
name: verify-gate
description: Prove a job is done by running its verification gate and reading the raw result before claiming success. Use before saying any build, data job or fix is finished, and when a gate fails and the temptation is to edit the check instead of the output.
---
# Verify gate

"Done" means an independent check passed, not that the work looks right.

## Steps
1. Find the gate: the charter's Verification gate section, a test suite, or a command the task names.
2. Run it and read the raw output, every FAIL line, not only the exit code.
3. On failure, fix the output that is wrong. Do not edit the gate, the manifest counts or the test
   to match bad output.
4. Run the gate again. Repeat until it passes or you can name exactly why it cannot.
5. In the reply, quote the gate's last line (for example `GATE PASS`) and the counts it checked.

## Counts must be real
Any count you report (rows in, rows out, pages built) must come from a command you ran on the
file, such as `wc -l` or a script, never from memory or from what the code was meant to do.

## If it cannot pass
Say which check fails, the raw line it printed, and what would be needed to make it pass.
A clear "fails because X" is worth more than a vague "mostly works".
