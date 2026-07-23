# view/game_loop.py
"""The real-time driver: clock in, pixels out — the visual sibling of the text ScriptRunner.

Each iteration it measures real elapsed time, advances the engine by that much (so arrivals,
collisions, cooldowns and the victory condition happen), lets the optional settlement detector turn
the new snapshot into events, renders the state through the injected BoardScene, and turns the
surface's input events into engine commands via the injected Controller. It decides no chess and
maps no pixels itself — the Renderer scales window coordinates, the Controller owns selection, and
the engine owns the rules.
"""
import time

from kongfuchess.view.rendering.renderer import CLICK, JUMP, QUIT
from kongfuchess.view.rendering.view_state import ViewState


class GameLoop:
    def __init__(self, engine, controller, board_view, renderer,
                 settlement_detector=None, move_feedback=None, clock=time.perf_counter):
        self._engine = engine
        self._controller = controller
        self._board_view = board_view
        self._renderer = renderer
        self._detector = settlement_detector
        self._feedback = move_feedback
        self._clock = clock

    def run(self):
        last = self._clock()
        try:
            while True:
                now = self._clock()
                dt_ms = int((now - last) * 1000)
                last = now
                if dt_ms > 0:
                    self._engine.wait(dt_ms)
                    if self._feedback is not None:
                        self._feedback.age(dt_ms)
                snapshot = self._engine.snapshot()
                if self._detector is not None:
                    self._detector.observe(snapshot, self._engine.game_time_ms())
                frame = self._board_view.render(self._view_state(snapshot), dt_ms)
                self._renderer.draw_frame(frame)
                if self._handle(self._renderer.poll_events()):
                    break
        finally:
            self._renderer.close()

    def _view_state(self, snapshot):
        """Gather this frame's facts from the engine and the controller — asking, never deciding.

        The legal destinations are the rules' answer about whatever the user selected; the engine
        returns nothing for an empty selection, so no emptiness check belongs here.
        """
        selected = self._controller.selected
        return ViewState(
            snapshot=snapshot,
            motions=tuple(self._engine.active_motions()),
            rests=tuple(self._engine.rest_windows()),
            selected=selected,
            targets=tuple(self._engine.legal_destinations(selected)),
            rejected=self._feedback.flash if self._feedback is not None else None,
        )

    def _handle(self, events) -> bool:
        """Apply input events; return True when the user asked to quit."""
        for event in events:
            if event.kind == QUIT:
                return True
            if event.kind == CLICK:
                self._flash_if_refused(self._controller.handle_click(event.x, event.y))
            elif event.kind == JUMP:
                self._controller.handle_jump(event.x, event.y)
        return False

    def _flash_if_refused(self, outcome):
        """Turn a refused move into a red flash on the cell it aimed at — the view's whole job here
        is to surface what the engine already decided; it re-judges nothing."""
        if self._feedback is None or outcome.result is None:
            return
        if not outcome.result.is_accepted:
            self._feedback.reject(outcome.target)
