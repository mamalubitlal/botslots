# OpenCode task: crash_triage

Crash triage (v2-63). Input: a traceback (+ optional log context). Explain the crash cause in plain language, then give a minimal suggested patch as a diff or code block. If the traceback is incomplete, state what extra lines are needed.

Output format: short markdown the user can read in the panel. Never fabricate facts not present in the input.
