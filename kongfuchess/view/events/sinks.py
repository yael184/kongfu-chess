# view/events/sinks.py
"""Placeholder sinks for the sound and animation bus consumers.

`LoggingSink` satisfies the `play(key)` interface the SoundObserver/AnimationObserver call, recording
each effect through stdlib logging rather than driving a real audio/animation backend. That keeps the
bus wiring end-to-end and observable today (and lays the groundwork for the "log all activity"
requirement) without pulling in a platform audio dependency; a real player drops in behind the same
`play(key)` interface later, in composition, with no change to the observers.
"""
import logging


class LoggingSink:
    def __init__(self, channel):
        self._log = logging.getLogger(channel)

    def play(self, key):
        self._log.info("play %s", key)
