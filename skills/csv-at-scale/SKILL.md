---
name: csv-at-scale
description: Process large CSVs (thousands of rows and up) with standard-library Python scripts that write results to disk, instead of reading rows into context. Use for filtering, deduplicating, normalising, scoring or splitting any list of companies or people.
---
# CSV at scale

## Workflow
1. Inspect shape only: `head -n 3 in/file.csv` and `wc -l in/file.csv`.
2. Write `out/process.py` (standard library `csv` module, no pandas required).
3. The script reads `in/`, writes every result file to `out/`, and prints at most 20 summary lines.
4. Run it, read the summary, and spot check 3 rows with `head`.
5. Write `out/manifest.json` from the script itself, so counts come from the data:
   `{"input_rows": N, "outputs": {"name.csv": rows}, "rule": "..."}`

## Correctness
- Keep the input's `id` column in every output so each row traces back to its source.
- Count rows with the csv reader, not `wc -l` (quoted fields can hold newlines).
- Normalise domains: lower case, strip scheme, `www.`, paths and trailing slashes.
- Deduplicate on the normalised key and report how many were dropped.
- Never fill a missing value with a guess. Leave it empty and count the blanks.
- Match places on the country part of a location, never on a bare two-letter code
  ("Lagos, LA, Nigeria" is not Louisiana). Region labels such as "Latin America" are not countries.

## Output
Reply with the rule applied, the output file names and the counts. No rows in the reply.
