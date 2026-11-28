# Codex stream fixture provenance

`codex_exec_json.jsonl` contains anonymized newline-delimited records based on
recorded `codex exec --json` samples in the SuperAgent Java reference project,
with usage fields cross-checked against local `codex-cli 0.164.0`
`codex exec --help`. Thread IDs and content were replaced with synthetic
values. It contains no credentials, personal data or enterprise content.

The fixture verifies parser mapping. It does not by itself prove a successful
live model call with the current authenticated Codex account.
