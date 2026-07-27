# protocol/version.py
"""The protocol version — a single code-level constant, the one source of truth both ends import.

It is deliberately not a config tunable: it is the contract between a client build and a server
build, not something an operator tweaks per deployment. Bump it whenever the envelope or any message
shape changes incompatibly; the codec rejects a frame whose version does not match.
"""
PROTOCOL_VERSION = 1
