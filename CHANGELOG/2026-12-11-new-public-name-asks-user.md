**A new public name in a library is always a design decision** (`AGENTS.md`, `OPERATIONS.md`) —
anything a library newly exports or documents for users, a module, class, function, method,
argument or attribute, is asked to USER, its ask is never due, and a pull request adding one merges
only once USER has confirmed it. A pull request's new names are one 🚀-able comment listing them; a
rename's new name counts, a name USER chose or one a declared protocol already has does not. The
bug test of *Bugs in a next repo* links it. USER, live on 2026-12-11: *"always ask me to confirm
when introducing a new public name in a library"*. Ruling: #268.
