"""mlets — a modern rebuild of the MultiLETS mutual-credit system.

The ``mlets.domain`` package is deliberately framework-free: pure business
rules, no I/O. The ``mlets.infra`` package speaks SQL directly. A web layer
sits on top once the stack is chosen.
"""

__version__ = "0.1.0"
