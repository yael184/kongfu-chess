# client/net_bus_adapter.py
"""Turns a forwarded EventFrame back into a bus event and republishes it on the client's local bus.

This is the client half of "bus events forwarded to clients": the server publishes on its engine's
bus and forwards each event over the wire; here the adapter reconstructs the very same event DTO and
publishes it locally, so the client's own consumers (score, moves log, sound, animation) react exactly
as they would in the single-process game — the same events, the same observers, no logic duplicated.
"""
from kongfuchess.protocol import codec


class NetBusAdapter:
    def __init__(self, bus):
        self._bus = bus

    def handle(self, event_frame):
        event = codec.decode_event(event_frame)
        if event is not None:
            self._bus.publish(event)
