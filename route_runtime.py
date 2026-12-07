"""Route execution state shared by the phone worker and the Tk event queue."""
import asyncio
import queue


class RouteSession:
    def __init__(self, points, mode, speed, dwell, stop, pause, emit):
        self.points = list(points)
        self.mode, self.speed, self.dwell = mode, speed, dwell
        self.stop, self.pause, self.emit = stop, pause, emit
        self.commands = queue.SimpleQueue()
        self.completed = 0
        self.current = None
        self.target = 0
        self.remaining = dwell
        self.paused_reported = False
        self.revision = 0

    def report(self, *, moved=False, paused=False):
        self.emit("progress", dict(point=self.current, completed=self.completed,
                  target=self.target, total=len(self.points), remaining=self.remaining,
                  moved=moved, paused=paused, revision=self.revision, mode=self.mode, active=True))

    async def gate(self):
        while self.pause.is_set() and not self.stop.is_set():
            if not self.paused_reported:
                self.paused_reported = True
                self.report(paused=True)
            await asyncio.sleep(.05)
        self.paused_reported = False
        changed = False
        while not self.commands.empty():
            points = self.commands.get_nowait()
            # The UI checks the same invariant before sending a command.
            if points[:self.completed] != self.points[:self.completed]:
                raise ValueError("已完成路標不可變更。")
            old_target = self.points[self.target] if self.target < len(self.points) else None
            old_remaining = self.remaining
            self.points = list(points)
            self.target = self.completed
            same_target = self.target < len(points) and points[self.target] == old_target
            self.remaining = old_remaining if same_target else self.dwell
            self.revision += 1
            changed = True
        return changed

    async def run(self, location, make_segments, interpolate):
        async def send(point):
            await asyncio.wait_for(location.set(*point), 8)
            self.current = point
            self.report(moved=True)

        try:
            await self.gate()
            if self.stop.is_set():
                return False
            await send(self.points[0])
            if self.mode == "walk":
                self.completed = 1
                self.target = 1
                self.report()
            while True:
                await self.gate()
                if self.stop.is_set():
                    return False
                if self.target >= len(self.points):
                    break
                target = self.points[self.target]
                if self.mode == "jump":
                    if self.current != target:
                        await send(target)
                    # A short active-time tick keeps countdowns and stop responsive.
                    while self.remaining > 0:
                        changed = await self.gate()
                        if self.stop.is_set():
                            return False
                        if changed:
                            break
                        interval = min(.1, self.remaining)
                        await asyncio.sleep(interval)
                        if self.pause.is_set():
                            continue
                        self.remaining = max(0., self.remaining - interval)
                        self.report()
                    if self.remaining > 0:
                        continue
                else:
                    segments = list(make_segments([self.current, target], self.speed))
                    if segments:
                        end, lat, lon, bearing, arc, duration = segments[0]
                        elapsed = 0.
                        revision = self.revision
                        while elapsed < duration:
                            changed = await self.gate()
                            if self.stop.is_set():
                                return False
                            if changed or revision != self.revision:
                                break
                            interval = min(.25, duration - elapsed)
                            await asyncio.sleep(interval)
                            if self.pause.is_set():
                                continue
                            if self.stop.is_set():
                                return False
                            elapsed += interval
                            await send(end if elapsed >= duration else interpolate(
                                lat, lon, bearing, arc * elapsed / duration))
                        if revision != self.revision:
                            continue
                self.completed = self.target + 1
                self.target = self.completed
                self.remaining = self.dwell
                self.report()
            return not self.stop.is_set()
        finally:
            try:
                await asyncio.wait_for(location.clear(), 8)
            except Exception as error:
                raise RuntimeError("無法恢復定位，請重接同一支手機後按「恢復定位」。") from error
