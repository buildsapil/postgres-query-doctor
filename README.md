# Postgres Query Doctor

Paste a slow SQL query. An AI agent tries indexes and rewrites on a sandbox copy of the
database, times each one for real, checks that rewrites return the same rows, and only
suggests the fixes that proved faster.

Most index advisors, and most AI suggestions, stop at the query planner's *estimate* of what
would help. The doctor builds the fix, measures it, and checks the answer didn't change.

**[Try the demo](https://buildsapil-postgres-query-doctor.static.hf.space)**: the web UI replaying
real diagnoses, plus the scorecard. To diagnose your own queries, run it yourself ([Setup](#setup)).

## Roadmap

1. ✅ **Demo database**: a real Stack Exchange dataset with the indexes left out
2. ✅ **Measuring lab**: time a query before and after a fix and compare the rows (no AI yet)
3. ✅ **The doctor**: an AI agent that reads the query plan, proposes fixes, tests them in the
   lab, and keeps only proven wins
4. ✅ **Web UI**: paste a query and watch the agent work
5. ✅ **Scorecard**: a benchmark of slow queries, scoring the doctor against plain AI advice and
   an existing index advisor
6. ✅ **Ship it**: an MCP server so AI coding tools can call it, a free replay demo, and a
   container for the live version

## Scorecard

Sixteen realistic slow queries on the demo database ([`bench/cases.toml`](bench/cases.toml)):
13 that a good index or rewrite can fix, and 3 controls that are already fine. Four systems answer
each one, and the lab judges every answer the same way:

- **Reference**: the fix I wrote by hand for each case, proven by the lab. This is the ceiling.
- **Dexter**: a popular automatic index advisor that picks indexes from the planner's estimates.
- **Plain AI**: the doctor's model (Gemini 3.5 Flash-Lite) and the same context, asked once for a
  fix, with no lab.
- **Doctor**: the AI doctor.

A query counts as **fixed** when the lab proves the fix at least 2x faster with identical rows.
Index fixes must also speed up the same query with other values (another user, another date), so
an index that only helps one user id doesn't count. Two runs of the AI systems:

| System | Fixed | Wrong rows | Helps only one value | Controls left alone | Cost per query |
|---|---|---|---|---|---|
| Reference (by hand) | 13/13 | 0 | 0 | 3/3 | - |
| Dexter | 7/13 | 0 | 0 | 3/3 | 0.2 s |
| Plain AI | 12/13 and 13/13 | 0 | 0 | 2/3 and 2/3 | 1 model call, 1.3K tokens, 1.6 s |
| **Doctor** | **13/13 and 13/13** | 0 | 0 | **3/3 and 3/3** | 2.9 model calls, 5.6K tokens, 7.7 s |

What it shows:

- **Dexter fixed 7 of 13**, each with a single index. On 3 queries it found no candidate at
  all: two need an index on an expression (`lower(display_name)`, `owner_user_id::text`), and
  one is a prefix search (`LIKE 'Erwin%'`, which needs a `text_pattern_ops` index). On the other
  3, its own estimates showed the right indexes cutting the cost by 63-82%, yet it suggested
  nothing ("Need 50% cost savings to suggest index"). All three need two indexes together.
- **Plain AI advice is a strong baseline.** The same model, asked once, fixed 25 of 26 runs and
  never returned wrong rows. Its misses: a partial index that only made one query 1.8x faster
  (it left out the index the `NOT EXISTS` needed), and an unneeded index on the 1,239-row tags
  table in both runs.
- **The doctor was the only AI system with no misses**: 26 of 26 fixed and every control left
  alone. In run 2, where both fixed all 13, its indexes totalled 125 MB against plain AI's
  157 MB. That costs about 4x the tokens and 5x the time of a single answer, and every number it
  reports was measured.
- **The benchmark found a flaw in the lab.** On a 0.65 ms query, one of the doctor's trials passed
  "every run beat every run", but the judge's fresh measurement found the same index slower (0.8x).
  Gains of a fraction of a millisecond are too close to timing noise to prove, and never worth
  an index, so the lab now requires a fix to save at least 1 ms per run ("too small to matter").
  The results above are from after that change.

Limits: one model, 16 queries that are mostly about missing indexes, two runs, one laptop.
Rewrites are written for the original values, so they can't be checked against the variant.
When a fixed query takes a fraction of a millisecond, the speedup ratio swings a lot between runs.

<details>
<summary>Every case (run 2)</summary>

| Case | reference | dexter | plain | doctor |
|---|---|---|---|---|
| A user's 10 most-upvoted answers | 8.3x | no fix suggested | 9.1x | 8.5x |
| How many answers each of a user's questions got | 14,660x | 41.3x | 15,756x | 16,283x |
| Unanswered questions with a tag, asked since a date | 20.6x | no fix suggested | 24.3x | 24.9x |
| A user's 20 most recent comments | 468x | 122x | 655x | 627x |
| The comments on one post, oldest first | 443x | 483x | 604x | 606x |
| The edit history of one post | 7,927x | 7,585x | 1,119x | 935x |
| Which badges a user earned, and how often | 20.4x | 50.6x | 55.0x | 54.4x |
| Find a user by name, ignoring upper and lower case | 1,201x | no fix suggested | 944x | 1,043x |
| Users whose name starts with some text, best first | 192x | no fix suggested | 177x | 196x |
| The 20 newest questions | 1,098x | 803x | 9,364x | 609x |
| How many upvotes were cast in one month | 184x | 176x | 197x | 153x |
| A user's questions, with the id compared as text | 94.9x | no fix suggested | 878x | 1,268x |
| Posts a user wrote or last edited | 22.2x | no fix suggested | 14.3x | 36.4x |
| One post by its id (control) | left alone | left alone | left alone | left alone |
| The average length of every post (control) | left alone | left alone | left alone | left alone |
| Tags used more than 100 times (control) | left alone | left alone | unneeded change | left alone |

</details>

Run it yourself (about 6 minutes and 60 calls on Gemini's free tier). It writes
`bench/results.jsonl` and `bench/results.md`, and an interrupted run picks up where it stopped:

```bash
uv run query-doctor bench                                  # all four systems
uv run query-doctor bench --systems reference,dexter       # no AI, under a minute
```

## The doctor

"How many answers did each of this user's questions get?" takes over a second, because a
subquery reads the whole posts table once per question. The doctor tries four fixes, checks
whether each index is pulling its weight, and recommends the one the lab proved:

```console
$ uv run query-doctor diagnose examples/answer_counts.sql
Diagnosing examples/answer_counts.sql with google:gemini-3.5-flash-lite

Trial 1   CREATE INDEX idx_posts_owner_user_id_post_type_id ON posts (owner_user_id, post_type_id);
          CREATE INDEX idx_posts_parent_id ON posts (parent_id);
          -> faster, 11,878x; rows: identical (proven)

Trial 2   CREATE INDEX idx_posts_owner_user_id_post_type_id ON posts (owner_user_id, post_type_id);
          -> slower, 0.75x; rows: identical

Trial 3   CREATE INDEX idx_posts_parent_id ON posts (parent_id);
          -> faster, 29.8x; rows: identical (proven)

Trial 4   CREATE INDEX idx_posts_owner_user_id_post_type_id_id_title ON posts (owner_user_id, post_type_id, id, title);
          CREATE INDEX idx_posts_parent_id ON posts (parent_id);
          -> faster, 23,698x; rows: identical (proven)

Problem   The query has to perform full sequential scans on the posts table for both finding the
          user's questions and counting the answers for each question, resulting in heavy disk I/O
          and CPU usage.
Fix       trial 1
          CREATE INDEX idx_posts_owner_user_id_post_type_id ON posts (owner_user_id, post_type_id);
          CREATE INDEX idx_posts_parent_id ON posts (parent_id);
Measured  1,176.0 ms -> 0.10 ms median, 11,878x faster (every run with the fix beat every run without it)
          rows identical, new indexes 6.4 MB
Why       Creating an index on `owner_user_id` and `post_type_id` allows the database to instantly
          find the user's questions without scanning the entire table, and adding an index on
          `parent_id` makes counting the answers for each question extremely fast. Together, they
          eliminate the sequential scans and allow efficient index lookups for both the questions
          and their answers.
Cost      5 model calls, 12,131 tokens, 4 trials, 60 s
```

Results on all three examples with the default model (one run each; when the fixed query takes
a fraction of a millisecond, the ratio moves a lot between runs):

| Example | The doctor's proven fix | Speedup | Model calls | Tokens | Time |
|---|---|---|---|---|---|
| [`top_answers`](examples/top_answers.sql) | indexes on `posts (owner_user_id, post_type_id)` and `votes (post_id, vote_type_id)` | 8.6x | 4 | 12.1K | 9 s |
| [`answer_counts`](examples/answer_counts.sql) | indexes on `posts (owner_user_id, post_type_id)` and `posts (parent_id)` | 22,007x | 5 | 12.0K | 65 s |
| [`unanswered`](examples/unanswered.sql) | a partial index on questions' `(post_type_id, creation_date)` and one on `posts (parent_id)` | 28.9x | 4 | 10.0K | 9 s |

How it works:

1. **Context first, without AI.** Plain code collects the query's `EXPLAIN ANALYZE` plan and,
   for every table it reads, the row count, column statistics and existing indexes. The model
   gets all of it in its first message (about 1,300 tokens for the example above), so its calls
   go to testing fixes, not to looking around.
2. **One tool: `try_fix`.** The model proposes trial indexes, a rewrite, or both. The lab tests
   each one under the same rules as the `try-fix` command below and reports back. The model gets
   at most 5 trials.
3. **It can't make up numbers.** The model only chooses which trial to recommend and explains
   why. Every number in the report comes from the lab. If the model recommends a trial the lab
   didn't prove (faster *and* identical rows), the answer is refused and it has to choose again.
4. **Cost is reported.** Each diagnosis ends with its model calls, tokens and time.

Any [Pydantic AI](https://ai.pydantic.dev) model works; both models below have free API keys.
The default is Google's `gemini-3.5-flash-lite`: across these examples it succeeded every time
and found the stronger fixes. Groq's `gpt-oss-120b` (`--model groq:openai/gpt-oss-120b`) found
40x on `answer_counts` and 1.6x on `unanswered`, and failed on `top_answers` when Groq couldn't
parse the model's own reply. Comparing models properly is what the scorecard is for.

The tests drive the agent with a scripted model, so CI checks the whole loop (context, tool
calls, lab trials, the "proven fixes only" rule) against a real database, without an API key.

## Web UI

![A diagnosis in progress: the plan has been read and the lab is testing the first fix](docs/web-ui.jpg)

```bash
uv run query-doctor serve            # the API, on port 8000
cd web && pnpm install && pnpm dev   # the UI, on http://localhost:5173
```

Pick an example or paste a query, choose a model, and watch the trials arrive as the lab
finishes them. Each card shows the fix, the before and after times, whether the rows matched,
and how big the indexes are. The final card shows the proven fix with a copy button, and
"What the AI sees" opens the exact context the model was given.

How it's built:

- **Streaming.** `POST /api/diagnose` (FastAPI) streams server-sent events: `context`, then
  `trial` (once when it starts, again when the lab is done), then `diagnosis` or `error`.
- **One at a time.** The doctor runs in a worker thread, and diagnoses take turns: two at once
  would share the machine and distort each other's timings.
- **Frontend.** React, TypeScript, Vite and Tailwind. The stream is read with `fetch` and a
  small parser, because the browser's `EventSource` can't send a POST.
- **Tests.** The API tests use the scripted model. The frontend tests (Vitest and Testing
  Library) replay a recorded event stream through the real components.

## Use it from Claude Code, Cursor and other AI tools (MCP)

The project is also an [MCP](https://modelcontextprotocol.io) server, so a coding agent can use
the lab directly. Ask your agent why a query is slow, and it can measure its own fix before
showing it to you: the same "AI proposes, lab proves" idea, with the agent you already use.

```bash
claude mcp add query-doctor -- uv run --directory /path/to/postgres-query-doctor query-doctor mcp
```

For Cursor and other MCP clients, the same command goes in their config:

```json
{
  "mcpServers": {
    "query-doctor": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/postgres-query-doctor", "query-doctor", "mcp"]
    }
  }
}
```

| Tool | What it does |
|---|---|
| `describe_query(query)` | The plan, plus row counts, column statistics and indexes of every table the query reads |
| `try_fix(query, indexes, rewrite)` | The lab: times the fix against the original, checks the rows, rolls everything back |
| `diagnose(query)` | The full doctor, with its own model |

It reads `DATABASE_URL` and the API keys from the project's `.env`. Point it at a sandbox copy,
never at production: a trial index blocks writes to its table while it's measured. Mistakes come
back as errors the agent can read and act on, such as "not a CREATE INDEX statement".

## Deploy

There are two ways to put it online: a free replay demo, and the full live version.

### Free replay demo (static files)

The real web UI, playing back recordings of real diagnoses of the three examples, plus the
scorecard. It's plain files, so it's free to host and can't run a query or spend API quota.
Visitors can't diagnose their own queries; a banner says it's a recording and points to this repo.

On Hugging Face, create a Space with SDK **Static** and template **Blank**, then log in once and
deploy:

```bash
uvx --from huggingface_hub hf auth login
deploy/huggingface/deploy.sh <your-username>/<space-name> https://github.com/<you>/postgres-query-doctor
```

Only the built files and the Space's page are uploaded. `cd web && pnpm build:replay` builds the
same files into `web/dist-replay` for any other static host, such as GitHub Pages. To record fresh
diagnoses (needs the demo database and an API key):
`uv run python deploy/record_replay.py web/src/replay-data.json`.

### Live demo (any container host)

The [Dockerfile](Dockerfile) builds the whole live app into one container: PostgreSQL 18 and
HypoPG, the demo data (loaded while the image is built, so it starts ready), the API, and the web
UI. It listens on port 7860 and needs `GOOGLE_API_KEY`:

```bash
docker build -t query-doctor . && docker run -p 7860:7860 -e GOOGLE_API_KEY=... query-doctor
```

It runs on any host that runs containers, including a Hugging Face Docker Space (which needs a
paid PRO plan). Because strangers would run SQL on it, it's locked down further than a local run:

- **A limited database user.** The app connects as `doctor`, which owns the demo tables (so it can
  build trial indexes) but isn't a superuser, so a query can't read server files or run programs.
  A test checks exactly that.
- **Rate limits.** Each visitor gets 5 diagnoses per hour, and the whole demo 150 per day.
- **Short statements.** Every statement stops after 15 seconds instead of 60.
- **Local socket only.** Postgres doesn't listen on the network at all.

The limits are environment variables (`QUERY_DOCTOR_DIAGNOSES_PER_HOUR`,
`QUERY_DOCTOR_DIAGNOSES_PER_DAY`, `QUERY_DOCTOR_TIMEOUT_S`), unset for local use.

## The measuring lab

Give it a slow query and a fix: trial indexes, a rewritten query, or both. It tells you whether
the fix is faster, by how much, and whether the query still returns the same rows. All three
examples below run on the demo database and come from [`examples/`](examples/). Timings depend
on the machine and how busy it is; these are from an Apple M2 laptop.

**An index that helps.** "A user's 10 most-upvoted answers" reads every row of two tables:

```console
$ uv run query-doctor try-fix examples/top_answers.sql \
    --index "CREATE INDEX ON posts (owner_user_id)" --index "CREATE INDEX ON votes (post_id)"
Before  45.2 ms median (43.7-46.1 ms over 5 runs), 10 rows
        Seq Scan on votes; Seq Scan on posts
After   5.2 ms median (5.1-5.7 ms over 5 runs), 10 rows
        Bitmap Heap Scan on posts; Bitmap Index Scan using posts_owner_user_id_idx; Index Scan on votes using votes_post_id_idx
Index   posts_owner_user_id_idx: 2.8 MB, built in 61 ms
Index   votes_post_id_idx: 11.4 MB, built in 201 ms
Results identical: same rows in the same order
Verdict faster, 8.7x (every run with the fix beat every run without it)
```

**A rewrite that helps.** A subquery that runs once per question becomes a single join:

```console
$ uv run query-doctor try-fix examples/answer_counts.sql --rewrite examples/answer_counts_rewrite.sql
Before  883.4 ms median (875.9-902.9 ms over 5 runs), 25 rows
        Seq Scan on posts; Seq Scan on posts
After   41.5 ms median (40.8-47.5 ms over 5 runs), 25 rows
        Seq Scan on posts; Seq Scan on posts
Results identical: same rows in the same order
Verdict faster, 21.3x (every run with the fix beat every run without it)
```

**A rewrite that looks right but isn't.** Swapping `NOT EXISTS` for `NOT IN` returns nothing,
because `parent_id` is NULL on every question:

```console
$ uv run query-doctor try-fix examples/unanswered.sql --rewrite examples/unanswered_not_in.sql
Before  51.0 ms median (48.0-56.4 ms over 5 runs), 280 rows
        Seq Scan on posts; Seq Scan on posts
After   267.5 ms median (151.3-278.6 ms over 5 runs), 0 rows
        Seq Scan on posts; Seq Scan on posts
Results DIFFERENT ROWS: the rewrite changes the answer, so don't use it
Verdict slower, 5.2x (every run with the fix lost to every run without it)
```

### How it keeps the numbers honest

- **Warm-up first.** The first run of each side only loads data into memory and isn't counted;
  the timings are the next five runs.
- **Real timings.** Each run is `EXPLAIN ANALYZE` with `SERIALIZE`, so the time includes
  planning, executing and producing the rows, not the planner's guess.
- **No winner on noise.** "Faster" means every run with the fix beat every run without it.
  Overlapping runs give "no clear difference".
- **Too small to matter.** A fix must also save at least 1 ms per run. Smaller gains are too
  close to timing noise to prove, and aren't worth an index.
- **Indexes Postgres can't use yet.** A table with recently updated rows can make Postgres
  ignore a brand-new index until its transaction ends. The lab detects this and says
  "inconclusive" instead of reporting a false "no difference".

### How it keeps the database safe

- **Nothing sticks.** Every trial runs in a transaction that is always rolled back, so trial
  indexes disappear afterwards.
- **Queries can't write.** Queries run in a read-only transaction, so `DELETE` or
  `SELECT ... FOR UPDATE` fail.
- **One statement at a time.** Each statement is sent as a prepared statement, which Postgres
  refuses if it contains more than one. Otherwise `SELECT 1; COMMIT; DROP TABLE posts` could
  commit its way out of the rollback. There is a test for exactly that.
- **Fixes must be indexes.** Index fixes must be `CREATE INDEX` statements.
- **Limits.** Every statement stops after 60 seconds, and results over 100,000 rows are refused
  rather than compared.

Only point the lab at a sandbox copy: a trial index blocks writes to its table while the trial
runs.

## Setup

Needs macOS/Linux with PostgreSQL 18, [HypoPG](https://github.com/HypoPG/hypopg),
[uv](https://docs.astral.sh/uv/), 7-Zip, Node 24 with pnpm for the web UI, and
[Dexter](https://github.com/ankane/dexter) for the scorecard.

```bash
brew install postgresql@18 hypopg sevenzip dexter
uv sync
cp .env.example .env   # then add a free Gemini API key (Groq optional)
```

## Demo database

The demo data is the [dba.stackexchange.com](https://dba.stackexchange.com) data dump
(Stack Exchange's Q&A site for database admins): users, posts, votes, comments, badges,
post history, post links and tags.

```bash
# 330.6 MB; md5 31bfc712c84f97c7e6957935808dff4f
curl -L -o data/dba.stackexchange.com.7z \
  https://archive.org/download/stackexchange_20250331/stackexchange_20250331/dba.stackexchange.com.7z
7zz x -odata/raw data/dba.stackexchange.com.7z

createdb stackexchange_dba
export DATABASE_URL=postgresql:///stackexchange_dba
uv run query-doctor load-stackexchange data/raw
```

That's 3.1 million rows (about 1.2 GB) and loads in about a minute. Each table gets a primary
key and nothing else, like an app where nobody added the indexes its queries need. That is on
purpose: those missing indexes are what the doctor has to find.

Use the 2025-03-31 dump. Dumps from 2025-06-30 onward include deliberately fake rows.

## Development

```bash
uv run pytest            # needs a local Postgres; tests use throwaway databases
uv run ruff format --check . && uv run ruff check .
uv run mypy src tests deploy

cd web
pnpm test
pnpm format:check && pnpm lint
pnpm build
```

CI runs all of these on every push and pull request, with the Python tests against Postgres 18.

## License

The code is MIT-licensed ([LICENSE](LICENSE)). The demo data comes from the Stack Exchange data dump and is licensed under
[CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) (older posts under CC BY-SA
2.5/3.0). Content by the users of [dba.stackexchange.com](https://dba.stackexchange.com),
from the community copy of the dump on the
[Internet Archive](https://archive.org/details/stackexchange_20250331). The data itself is not
stored in this repository.
