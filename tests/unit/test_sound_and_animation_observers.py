"""The two new bus consumers — sound and start/end animation. Pure logic: each translates an event
into a play(key) call on an injected sink, so a fake sink records exactly what would have played."""
from kongfuchess.bus.event_bus import EventBus
from kongfuchess.bus.events import (CaptureResolved, GameEnded, GameStarted, MoveResolved,
                                    PromotionResolved)
from kongfuchess.view.events.observers.animation_observer import (AnimationObserver, END_ANIMATION,
                                                                  START_ANIMATION)
from kongfuchess.view.events.observers.sound_observer import (CAPTURE_SOUND, PROMOTION_SOUND,
                                                              SoundObserver)


class FakeSink:
    """Records every play(key) call instead of touching an audio/animation backend."""

    def __init__(self):
        self.played = []

    def play(self, key):
        self.played.append(key)


# --- SoundObserver -----------------------------------------------------------------------------
def test_a_capture_plays_the_capture_sound():
    sink = FakeSink()
    SoundObserver(sink).on_capture(CaptureResolved("black", "rook"))
    assert sink.played == [CAPTURE_SOUND]


def test_a_promotion_plays_the_promotion_sound():
    sink = FakeSink()
    SoundObserver(sink).on_promotion(PromotionResolved("white", "queen"))
    assert sink.played == [PROMOTION_SOUND]


# --- AnimationObserver -------------------------------------------------------------------------
def test_game_started_plays_the_start_animation():
    sink = FakeSink()
    AnimationObserver(sink).on_game_started(GameStarted(0))
    assert sink.played == [START_ANIMATION]


def test_game_ended_plays_the_end_animation():
    sink = FakeSink()
    AnimationObserver(sink).on_game_ended(GameEnded(1234))
    assert sink.played == [END_ANIMATION]


# --- Through the bus ---------------------------------------------------------------------------
def test_the_consumers_fire_when_their_events_are_published_on_the_bus():
    bus = EventBus()
    sound, animation = FakeSink(), FakeSink()
    sound_obs, animation_obs = SoundObserver(sound), AnimationObserver(animation)
    bus.subscribe(CaptureResolved, sound_obs.on_capture)
    bus.subscribe(PromotionResolved, sound_obs.on_promotion)
    bus.subscribe(GameStarted, animation_obs.on_game_started)
    bus.subscribe(GameEnded, animation_obs.on_game_ended)

    bus.publish(GameStarted(0))
    bus.publish(MoveResolved("white", "N b1-c3", 1000))   # no sound consumer for a plain move
    bus.publish(CaptureResolved("black", "rook"))
    bus.publish(PromotionResolved("white", "queen"))
    bus.publish(GameEnded(5000))

    assert sound.played == [CAPTURE_SOUND, PROMOTION_SOUND]
    assert animation.played == [START_ANIMATION, END_ANIMATION]
