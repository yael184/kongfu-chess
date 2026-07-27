# bus/event_bus.py
"""EventBus — the Observer/pub-sub core (final_plan §7.6), the sole channel between the game logic
and its consumers.

Minimal and synchronous: no threads, no queue. Publishing is O(subscribers) and happens on the
publisher's stack, so a slow observer never blocks anyone else's tick. Subscribers register by event
type; publishing dispatches to the handlers for that exact type.

This layer is neutral — it imports nobody. The engine publishes to it and any surface (the OpenCV
panel, a sound player, a start/end animation, and — over a wire — the server) subscribes to it, so
neither end depends on the other.
"""
from collections import defaultdict


class EventBus:
    def __init__(self):
        self._handlers = defaultdict(list)

    def subscribe(self, event_type, handler):
        self._handlers[event_type].append(handler)

    def publish(self, event):
        for handler in self._handlers[type(event)]:
            handler(event)
