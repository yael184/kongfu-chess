# view/events/observers/sound_observer.py
"""Plays a sound effect in reaction to bus events (the spec's "adding sound" bus consumer).

Pure side-effect object with one injected collaborator: a `player` with `play(sound_key)`. It only
decides *which* sound belongs to *which* event — a capture and a promotion each have their own — and
delegates the actual playing, so it holds no audio backend and is trivially testable with a fake
player. Swapping the placeholder player for a real audio backend later touches only composition.
"""

CAPTURE_SOUND = "capture"
PROMOTION_SOUND = "promotion"


class SoundObserver:
    def __init__(self, player):
        self._player = player

    def on_capture(self, event):
        self._player.play(CAPTURE_SOUND)

    def on_promotion(self, event):
        self._player.play(PROMOTION_SOUND)
