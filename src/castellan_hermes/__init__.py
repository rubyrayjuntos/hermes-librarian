"""castellan_hermes: the Hermes Agent interface to castellan-mem.

Hermes discovers ``register`` through the ``hermes_agent.memory_providers`` entry point and
the plugin directory. The core (``hermes_librarian``) does not import this package.
"""

from __future__ import annotations

__version__ = "1.8.0"


def register(ctx):
    """Register the memory provider with Hermes' plugin context."""
    from .provider import HermesLibrarianMemoryProvider

    ctx.register_memory_provider(HermesLibrarianMemoryProvider())
