# 003 — Preserve native widgets across updates

Reconcile sibling positions underneath compatible Textual containers. Update
plain text and tables in place and replace a widget when its component or native
configuration changes. Unresolved references occupy a slot during streaming;
they disappear if still unresolved at the end. Form edits live outside the
widget tree; explicitly bound controls instead write a local OpenUI variable.

Action expressions are evaluated only after interaction. Conversation and URL
actions are messages for the host application, not implicit network or browser
operations. Query defaults can be displayed offline; no component runs tools.
