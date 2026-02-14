# From n8n to Code: A LightRAG Case Study

## The Workflow We're Converting

A GraphRAG system built in n8n that lets users chat with their documents. It has three jobs:

1. **AI Chat Agent** — User asks a question, it queries a knowledge graph, returns an answer
2. **Data Ingestion** — When files are added/updated in a shared Google Drive folder, download them and feed them into LightRAG
3. **Data Cleanup** — Periodically compare what's in Drive vs what's in LightRAG, delete orphaned documents

---

## How It Works in n8n Today

### Architecture (3 separate systems)

```
[User] → [n8n instance] → [LightRAG on Render] → [OpenAI API]
                ↕
        [Google Drive]
```

- **n8n** runs the workflow logic, handles triggers, orchestrates everything
- **LightRAG on Render** is a separate hosted server that stores the knowledge graph and handles queries
- **OpenAI** provides the LLM (GPT) for the chat agent and for LightRAG's internal graph-building
- **Google Drive** is the shared folder where the client's team drops documents

### What happens when a user asks a question

1. Chat message hits n8n's webhook
2. n8n sends it to an AI Agent node (GPT) with a system prompt that says "use the GraphRAG tool"
3. The AI Agent makes an HTTP call over the internet to the LightRAG server on Render
4. LightRAG searches the knowledge graph (which itself calls OpenAI for embeddings)
5. The answer travels back over the internet to n8n
6. n8n passes it through the AI Agent for formatting
7. The response goes back to the user

That's **3 network round trips** minimum for every single question.

### What happens when a document is added

1. n8n polls Google Drive every 60 seconds checking for new/updated files
2. When it finds one, it loops through each file one at a time
3. For each file: extract metadata → download from Drive (converting to plain text) → POST the file over the internet to LightRAG on Render
4. LightRAG processes the document (calls OpenAI to extract entities and relationships, builds the graph)

### What happens during cleanup

1. A scheduled trigger fires (currently disabled)
2. n8n fetches the file list from Google Drive AND the document list from LightRAG in parallel
3. A Code node (JavaScript) compares the two lists to find orphans — documents in LightRAG that no longer exist in Drive
4. For each orphan, n8n sends a DELETE request to LightRAG

### The node breakdown

| Node Type | Count | What it's doing |
|-----------|-------|----------------|
| HTTP Request nodes | 4 | Raw API calls to LightRAG (query, upload, list, delete) |
| Code nodes | 1 | JavaScript comparing two lists — already "real code" |
| Google Drive nodes | 4 | OAuth-authenticated Drive operations (the real value n8n provides) |
| AI/LLM nodes | 3 | Thin wrappers around OpenAI SDK |
| Flow control | 3 | Loop, Merge, Set — one-liners in any language |
| Triggers | 4 | Chat webhook, 2x Drive polling, scheduled cleanup |

**Key insight: only 4 out of 19 functional nodes are leveraging n8n's integration layer.** Everything else is either raw HTTP calls or code that's already been written by hand inside n8n.

---

## How It Would Work as Code

### Architecture (1 system)

```
[User] → [Your Python App (with LightRAG built in)] → [OpenAI API]
                    ↕
            [Google Drive]
```

- **One Python application** that contains everything: the chat endpoint, the ingestion logic, the cleanup job, and LightRAG itself
- **OpenAI** is still external (LightRAG needs it for embeddings and entity extraction — this doesn't change)
- **Google Drive** is still the shared folder for the client's team

LightRAG is no longer a separate server. It's a Python library imported directly into your app. The knowledge graph lives on disk (or in a database) right next to your application code.

### What happens when a user asks a question

1. Chat message hits your FastAPI endpoint
2. Your code calls `lightrag.query("question", mode="mix")` — a direct function call, no network
3. LightRAG searches the local knowledge graph
4. Optionally pass the result through OpenAI for formatting
5. Response goes back to the user

That's **1 network call** (OpenAI) instead of 3. The LightRAG query that used to travel across the internet now happens in-process.

### What happens when a document is added

1. A background task checks Google Drive periodically (or uses a webhook)
2. New files get downloaded via the Google Drive API
3. Text is extracted and passed directly to `lightrag.insert(text)` — no HTTP upload, no multipart form, just a function call
4. LightRAG processes the document internally

### What happens during cleanup

1. A scheduled background task runs (using APScheduler or similar)
2. Fetch the Drive file list via Google API
3. Compare against LightRAG's local document index
4. Delete orphans directly — no HTTP DELETE calls to a remote server

### The code structure

```
project/
  app.py              # FastAPI app — chat endpoint, ~50 lines
  ingest.py           # Google Drive sync + LightRAG insertion, ~60 lines
  cleanup.py          # Orphan detection and removal, ~40 lines
  config.py           # API keys, Drive folder ID, settings
  requirements.txt    # fastapi, lightrag-hku, openai, google-api-python-client
  .env                # Secrets (API keys, Google credentials)
```

Roughly **150-200 lines of Python** total for the same functionality.

---

## What You Actually Gain by Converting

### 1. Performance

**The biggest and most measurable win.**

In n8n, every query makes a round trip over the internet to the LightRAG server on Render. Render's free/cheap tiers also have cold starts — if nobody's used it in a while, the first request can take 30+ seconds while the server spins up.

In code, the LightRAG query is a local function call. The knowledge graph is on the same disk as your application. There is no network latency, no cold start, no serialization overhead between nodes.

For the ingestion pipeline, n8n processes files one at a time through a loop, with each iteration going through the execution engine, serializing data between nodes. In Python, you can process files in parallel with `asyncio` and insert them directly into LightRAG without any HTTP overhead.

**Estimated improvement: query response times go from seconds to milliseconds (excluding the OpenAI LLM call which stays the same either way).**

### 2. Cost

The n8n setup requires:
- An n8n instance (self-hosted or n8n Cloud — either costs money or a server)
- A Render deployment for LightRAG (separate server, separate cost)
- OpenAI API costs (same either way)

The code setup requires:
- One server/VPS running your Python app ($5-10/month on Railway, Fly.io, etc.)
- OpenAI API costs (same)

**You eliminate an entire server from the equation.** LightRAG isn't a service you're paying to host — it's a library that's part of your app.

### 3. Reliability

In the n8n version, a query failing can mean: n8n's execution engine had an issue, the network request to Render timed out, Render's server was cold-starting, LightRAG's HTTP layer threw an error, or the response was too large for n8n to handle. Debugging means clicking through n8n's execution history trying to figure out which node failed and why.

In the code version, if something fails you get a Python stack trace pointing to the exact line. You can add try/except around specific operations, retry individual failed files during ingestion, and log everything however you want.

### 4. Flexibility

Things you can do in code that are awkward or impossible in n8n:

- **Stream chat responses** — send tokens to the user as they're generated instead of waiting for the full response
- **Custom chunking strategies** — control exactly how documents are split before going into the knowledge graph
- **Caching** — cache frequent queries or embeddings to reduce OpenAI costs
- **Batch processing** — ingest multiple documents in parallel instead of one-at-a-time loops
- **Custom query modes** — combine LightRAG results with other data sources before responding
- **Proper conversation memory** — store chat history in a database with user sessions, not just a buffer window

### 5. Maintainability

- **Version control** — your logic lives in Python files that produce meaningful git diffs. n8n workflow JSON diffs are unreadable
- **Testing** — you can write unit tests for the orphan detection logic, the query formatting, the ingestion pipeline. You cannot unit test an n8n workflow
- **Code review** — a teammate can read your Python and understand it. Reading a 700-line JSON workflow requires importing it into n8n and clicking through nodes
- **Refactoring** — renaming a variable, extracting a function, changing the flow — all standard development practices that are natural in code and painful in a visual editor

### 6. Client Handoff

When you hand a client a code-based solution:
- It deploys like any standard web application
- Any developer can maintain it
- Standard monitoring and logging tools work out of the box
- It can be containerized (Docker) for consistent deployments

When you hand a client an n8n workflow:
- They need an n8n instance running somewhere
- They need a separate LightRAG server running somewhere
- Maintenance requires understanding n8n's visual editor
- Monitoring requires n8n's built-in tools or custom workarounds

---

## Where n8n Still Wins

This isn't a story about n8n being bad. It's about using the right tool for the job.

### n8n is better when:

**The workflow is mostly connecting services together.** If your automation is "when a new row appears in Google Sheets, send a Slack message and create a Trello card" — n8n does that in 4 nodes and 2 minutes. Writing that in code means dealing with 3 different OAuth setups, SDKs, and webhook configurations. Not worth it.

**Non-developers need to build or maintain it.** A marketing team automating their lead pipeline in n8n is empowering. Asking them to maintain a Python codebase is not.

**You're prototyping.** Need to quickly test whether a workflow concept works before investing in a proper implementation? n8n lets you drag, drop, and test in minutes. It's an excellent sketching tool.

**The logic is simple and linear.** Webhook comes in → transform data → send it somewhere → done. n8n was built for this and it's great at it.

**You need built-in execution history.** Every n8n execution is logged with full data at each node. Replicating this in code requires setting up proper logging infrastructure.

### n8n is worse when:

**You're writing more code than connecting services.** If your workflow is full of Code nodes, you've already left the visual paradigm. You're writing code with worse tooling and extra overhead.

**Performance matters.** Every node hop adds latency. Every external service call adds a network round trip. For AI agent workflows that make multiple tool calls in a loop, this adds up fast.

**The system is complex enough to need tests.** You cannot unit test an n8n workflow. If your automation is important enough that bugs would cause real problems, you need testable code.

**You need fine-grained control.** Streaming, custom retry logic, parallel processing, connection pooling, caching — these are standard in code and either impossible or hacky in n8n.

**Multiple developers need to collaborate.** n8n workflows don't merge well in git. Code does.

---

## When a Client Says "My Team Needs This"

This is where the gap between n8n and code becomes impossible to ignore.

### The scaling question

Imagine a client says: "This is great, but I need my team of 15 people to use it at the same time." Here's what that looks like for each version:

### Scaling the n8n version

You're now trying to scale **three separate systems** that were never designed to work together under load:

1. **n8n itself becomes a bottleneck.** Every chat message is a workflow execution. Every Drive sync is a workflow execution. They're all competing for the same execution slots. On n8n Cloud, you're paying per execution and hitting concurrency limits. Self-hosted, you're managing an n8n server that needs its own database and enough resources to handle parallel executions.

2. **LightRAG on Render can't scale horizontally.** It's a single server instance. If 10 people query it at once, they're all hitting the same process. Render doesn't give you load balancing across multiple LightRAG instances without significant rearchitecting.

3. **The Drive sync and cleanup workflows compete with chat.** They're running on the same n8n instance, consuming the same execution capacity. A heavy sync job could slow down chat responses for everyone.

4. **You're managing three deployment targets.** n8n needs to be up. LightRAG on Render needs to be up. If either goes down, the whole system breaks. That's two separate monitoring setups, two separate update processes, two separate points of failure.

**The honest answer: you'd end up rewriting it in code anyway.** There's no clean path from "n8n workflow talking to a single Render instance" to "production system handling 15 concurrent users."

### Scaling the code version

The path is straightforward because you control everything:

1. **Swap LightRAG's file storage for PostgreSQL.** LightRAG supports this natively — change the init config, point it at a managed Postgres database. Now multiple app instances can read/write the knowledge graph concurrently.

2. **Run multiple app instances behind a load balancer.** Your FastAPI app is stateless (chat history comes from the client). Spin up 2-4 instances and distribute traffic. Standard web scaling.

3. **Separate the background jobs.** Move the Drive sync and cleanup to a dedicated worker process (or use Celery + Redis). The web instances handle chat, the worker handles ingestion. They don't compete.

4. **One database to manage.** Postgres holds the knowledge graph, vectors, and document metadata. One backup strategy, one monitoring target, one scaling lever.

### What production deployment actually looks like

| | n8n Version | Code Version |
|---|---|---|
| **For a demo/prototype** | Faster to set up, works great | Slightly more setup, same result |
| **For a team of 15** | Hit walls everywhere, likely need rewrite | Swap storage to Postgres, add instances |
| **Infrastructure** | n8n server + LightRAG on Render + databases for both | App instances + one Postgres database |
| **Concurrent users** | Limited by n8n execution slots + single LightRAG server | Limited by Postgres connections (hundreds) |
| **Monthly cost (team use)** | n8n Cloud plan + Render paid tier = $40-80+ | VPS + managed Postgres = $15-30 |
| **Path to scale** | Rewrite in code | Add more instances |
| **DevOps complexity** | Manage 3 systems | Manage 1 app + 1 database |

### The real takeaway

n8n is perfect for proving the concept. You built the GraphRAG workflow, showed the client it works, got the green light. That's exactly what n8n is for.

But when the requirements shift from "make it work" to "make it work for my team, reliably, every day" — that's when code gives you a path forward that n8n can't. The code version isn't just a rewrite of the same thing. It's a foundation you can actually build on.

---

## The Rule of Thumb

> **If more than 30% of your nodes are Code nodes, you should be in code.**

For this LightRAG workflow, only 4 out of 19 nodes are doing something that n8n's integration layer actually helps with (Google Drive OAuth). The rest is HTTP calls and JavaScript that would be simpler as a Python script.

That doesn't mean you should rewrite every n8n workflow. It means you should recognize when you've outgrown the tool — when n8n has gone from accelerating your work to adding overhead to it.

**n8n is a prototyping and integration tool. Code is a production runtime.** The best workflow is often: design in n8n, validate the concept, then graduate to code when complexity or performance demands it.

---

## Summary

| | n8n Version | Code Version |
|---|---|---|
| **Architecture** | 3 systems (n8n + Render + OpenAI) | 1 system (Python app + OpenAI) |
| **Query latency** | Multiple network round trips | Local function call + OpenAI |
| **Infrastructure cost** | 2 servers | 1 server |
| **Lines of logic** | ~19 nodes + JSON config | ~150-200 lines of Python |
| **Testable** | No | Yes |
| **Streamable responses** | No | Yes |
| **Version controllable** | Technically (JSON diffs are unreadable) | Yes (clean Python diffs) |
| **Can a developer maintain it** | Needs n8n knowledge | Standard Python |
| **Cold start risk** | Yes (Render) | No (LightRAG is in-process) |
| **Setup time** | Faster initial setup | Faster long-term development |
| **Scaling path** | Rewrite in code | Add instances + swap to Postgres |
| **Concurrent team use** | Bottlenecked by n8n + single Render server | Horizontally scalable |
