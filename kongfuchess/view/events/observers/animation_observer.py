# view/events/observers/animation_observer.py
"""Plays a start/end animation in reaction to the game's lifecycle events (the spec's "game start/end
animations" bus consumer).

Pure side-effect object with one injected collaborator: an `animator` with `play(animation_key)`. It
maps GameStarted -> the opening animation and GameEnded -> the closing one and delegates the playing,
so it owns no rendering and is trivially testable with a fake animator. The placeholder animator is
swapped for a real one in composition without touching this class.
"""

START_ANIMATION = "start"
END_ANIMATION = "end"


class AnimationObserver:
    def __init__(self, animator):
        self._animator = animator

    def on_game_started(self, event):
        self._animator.play(START_ANIMATION)

    def on_game_ended(self, event):
        self._animator.play(END_ANIMATION)
