"""Checkpointer factory.

A LangGraph checkpointer persists the graph state at every step. The workflow
needs one because a question that is escalated to a human reviewer *pauses* the
graph (``interrupt``) and must be resumable later, possibly minutes or hours on.

Backends
--------
memory   Process memory. Fast and dependency-free; state is lost on restart and is
         not shared between replicas. Default, suitable for tests and local runs.
sqlite   A file on local disk (``CHECKPOINT_PATH``). Survives restarts of a single
         instance. Not shared between replicas, so run one replica or use sticky
         routing. Requires the ``langgraph-checkpoint-sqlite`` package.

For a multi-replica deployment use a shared database (for example Postgres via
``langgraph-checkpoint-postgres``). That backend is intentionally not wired up
here: it is a separate piece of infrastructure and would be untested code.
"""

import logging

logger = logging.getLogger("app.checkpointing")

SUPPORTED_BACKENDS = ("memory", "sqlite")


def make_checkpointer(settings):
    backend = settings.checkpoint_backend

    if backend == "memory":
        try:
            from langgraph.checkpoint.memory import InMemorySaver
        except ImportError:  # older langgraph releases
            from langgraph.checkpoint.memory import MemorySaver as InMemorySaver
        logger.info("Checkpointer: in-memory (state is lost on restart)")
        return InMemorySaver()

    if backend == "sqlite":
        import sqlite3

        from langgraph.checkpoint.sqlite import SqliteSaver

        # check_same_thread=False: FastAPI serves sync endpoints from a thread pool.
        # SqliteSaver serialises access with its own lock.
        connection = sqlite3.connect(settings.checkpoint_path, check_same_thread=False)
        logger.info("Checkpointer: sqlite at %s", settings.checkpoint_path)
        return SqliteSaver(connection)

    raise ValueError(
        f"Unsupported CHECKPOINT_BACKEND {backend!r}; expected one of {', '.join(SUPPORTED_BACKENDS)}"
    )
