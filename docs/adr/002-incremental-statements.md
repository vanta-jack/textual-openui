# 002 — Commit complete statements and preview the tail

OpenUI Lang allows forward references and introduces an explicit `root` entry.
Cache parsed statements at top-level newlines and provisionally parse the
unfinished tail. Never commit synthetic closing tokens or partial text as a
completed statement. Resolve references against the latest snapshot on each
update so a later definition can fill a placeholder and a redeclaration can
replace an earlier one. Closing the stream disables tail recovery.

Reference: [OpenUI Lang 1.0 specification](https://www.openui.com/docs/openui-lang/specification)
and its linked v0.5 specification.
