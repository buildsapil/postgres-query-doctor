---
title: Postgres Query Doctor
emoji: 🩺
colorFrom: green
colorTo: blue
sdk: static
app_file: index.html
license: mit
short_description: AI proposes fixes for slow SQL; a lab proves them
---

# Postgres Query Doctor

Paste a slow SQL query. An AI proposes indexes and rewrites; a lab builds each one on a sandbox
copy of the database, times it for real, checks the rows didn't change, and rolls it back. Only
proven fixes are recommended.

This Space is the replay demo: the real web UI playing back recordings of real diagnoses on the
[dba.stackexchange.com](https://dba.stackexchange.com) data dump (by its users, CC BY-SA 4.0),
plus the scorecard. To diagnose your own queries, run the project yourself.
