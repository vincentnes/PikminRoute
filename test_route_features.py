import asyncio
import math
from pathlib import Path
import sys
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from route_runtime import RouteSession
from sweep_route import generate_sweep, inside
import pikmin_route as app
from route_map import RouteMap


class Location:
    def __init__(self):
        self.points = []
        self.cleared = 0

    async def set(self, *point):
        self.points.append(point)

    async def clear(self):
        self.cleared += 1


async def until(condition):
    async with asyncio.timeout(3):
        while not condition():
            await asyncio.sleep(.01)


class RuntimeTests(unittest.IsolatedAsyncioTestCase):
    def session(self, points, mode="walk", dwell=.3):
        self.events = []
        self.location = Location()
        self.stop, self.pause = threading.Event(), threading.Event()
        s = RouteSession(points, mode, 18, dwell, self.stop, self.pause,
                         lambda kind, value: self.events.append(value))
        self.task = asyncio.create_task(s.run(self.location, app.route_segments, app.interpolate))
        return s

    async def test_walk_pause_edit_from_actual_position(self):
        points = [(24.,120.),(24.00005,120.),(24.0001,120.)]
        s = self.session(points)
        await until(lambda: len(self.location.points) >= 2)
        self.pause.set()
        await until(lambda: self.events[-1]["paused"])
        paused_point = s.current
        count = len(self.location.points)
        await asyncio.sleep(.15)
        self.assertEqual(len(self.location.points), count)
        replacement = [points[0],(paused_point[0],120.00001)]
        s.commands.put(replacement)
        self.pause.clear()
        self.assertTrue(await asyncio.wait_for(self.task,3))
        self.assertEqual(self.location.points[-1],replacement[-1])
        self.assertNotIn(points[1],self.location.points)
        self.assertEqual(self.location.points.count(points[0]),1)
        self.assertEqual(s.completed,2)
        self.assertEqual(self.location.cleared,1)

    async def test_jump_pause_preserves_remaining_and_replacement(self):
        points=[(1.,2.),(1.,2.1)]
        s=self.session(points,"jump",.4)
        await until(lambda: s.remaining < .4)
        self.pause.set()
        await until(lambda: self.events[-1]["paused"])
        remaining=s.remaining
        await asyncio.sleep(.2)
        self.assertEqual(s.remaining,remaining)
        s.commands.put([points[0],(1.,2.2)])
        self.pause.clear()
        self.assertTrue(await asyncio.wait_for(self.task,3))
        self.assertEqual(self.location.points,[(1.,2.),(1.,2.2)])

    async def test_stop_while_paused_and_duplicate_points(self):
        s=self.session([(1.,2.),(1.,2.),(1.,3.)],"jump",10)
        await until(lambda: s.current is not None)
        self.pause.set()
        await until(lambda: self.events[-1]["paused"])
        self.stop.set()
        self.assertFalse(await asyncio.wait_for(self.task,.5))
        self.assertEqual(self.location.cleared,1)
        self.assertEqual(s.completed,0)

    async def test_completed_prefix_rejected_and_cleanup(self):
        s=self.session([(1.,2.),(1.01,2.)])
        await until(lambda: s.completed==1)
        self.pause.set()
        await until(lambda: self.events[-1]["paused"])
        s.commands.put([(9.,9.),(1.01,2.)])
        self.pause.clear()
        with self.assertRaises(ValueError):
            await self.task
        self.assertEqual(self.location.cleared,1)

    async def test_disconnect_still_clears(self):
        class Broken(Location):
            async def set(self,*point): raise OSError("disconnect")
        loc=Broken()
        s=RouteSession([(1.,2.)],"jump",18,.1,threading.Event(),threading.Event(),lambda *a:None)
        with self.assertRaises(OSError):
            await s.run(loc,app.route_segments,app.interpolate)
        self.assertEqual(loc.cleared,1)

    async def test_pause_at_last_point_can_append_more(self):
        points=[(1.,2.)]
        stop,pause=threading.Event(),threading.Event()
        loc=Location()
        def emit(kind,progress):
            if progress['completed']==1 and progress['total']==1:
                pause.set()
        s=RouteSession(points,'walk',18,.1,stop,pause,emit)
        task=asyncio.create_task(s.run(loc,app.route_segments,app.interpolate))
        await until(lambda:s.paused_reported)
        s.commands.put(points+[(1.000001,2.)])
        pause.clear()
        self.assertTrue(await asyncio.wait_for(task,2))
        self.assertEqual(s.completed,2)
        self.assertEqual(loc.points[-1],(1.000001,2.))


class SweepTests(unittest.TestCase):
    rectangle=[(24.,120.),(24.,120.002),(24.002,120.002),(24.002,120.)]

    def test_directions_spacing_and_open_end(self):
        for direction in ("north_south","east_west"):
            route=generate_sweep(self.rectangle,30,direction)
            self.assertGreater(len(route),4)
            self.assertNotEqual(route[0],route[-1])
            for lat,lon in route:
                self.assertTrue(24.-1e-9<=lat<=24.002+1e-9)
                self.assertTrue(120.-1e-9<=lon<=120.002+1e-9)
            axis=1 if direction=="north_south" else 0
            self.assertAlmostEqual(route[0][axis],route[1][axis])
        self.assertGreater(len(generate_sweep(self.rectangle,10)),len(generate_sweep(self.rectangle,50)))

    def test_concave_connections_stay_in_area(self):
        polygon=[(0.,0.),(0.,.003),(.003,.003),(.003,.002),(.001,.002),(.001,.001),(.003,.001),(.003,0.)]
        for direction in ("east_west","north_south"):
            route=generate_sweep(polygon,35,direction)
            for a,b in zip(route,route[1:]):
                for fraction in (.1,.5,.9):
                    point=(a[0]+(b[0]-a[0])*fraction,a[1]+(b[1]-a[1])*fraction)
                    self.assertTrue(inside(point,polygon),point)

    def test_bad_regions_and_density(self):
        for polygon,spacing in ((self.rectangle,float('nan')),(self.rectangle,0),
            ([(0.,0.),(.001,.001),(0.,.001),(.001,0.)],30),
            ([(0.,0.),(0.,.001),(0.,.002)],30),
            ([(0.,0.),(0.,2.),(2.,2.)],30)):
            with self.assertRaises(ValueError): generate_sweep(polygon,spacing)

    def test_dateline_small_region(self):
        route=generate_sweep([(1.,179.999),(1.,-179.999),(1.001,-179.999),(1.001,179.999)],30)
        self.assertGreater(len(route),2)
        self.assertTrue(all(abs(lon)>179.99 for lat,lon in route))


class WindowTests(unittest.TestCase):
    def setUp(self):
        self.root=app.tk.Tk()
        self.root.withdraw()
        self.window=app.RouteWindow(self.root)
        original=RouteMap.draw
        self.no_tiles=patch.object(RouteMap,"draw",lambda instance,*args,**kw: original(instance,fetch=False))
        self.no_tiles.start()

    def tearDown(self):
        m=self.window.route_map
        if m is not None and m.winfo_exists(): m.destroy()
        for timer in self.root.tk.call('after','info'):
            self.root.after_cancel(timer)
        self.root.destroy()
        self.no_tiles.stop()

    def test_progress_lock_detach_and_cancel(self):
        w=self.window
        points=[(24.,120.),(24.001,120.),(24.002,120.)]
        w.set_route_points(points)
        w.action="play"; w.running_points=points
        w.progress=dict(point=(24.0005,120.),completed=1,target=1,total=3,remaining=10)
        w.update_mode(); w.paint_progress()
        self.assertEqual(str(w.route['state']),"disabled")
        self.assertTrue(w.route.tag_ranges("route-completed"))
        self.assertTrue(w.route.tag_ranges("route-target"))
        w.toggle_editor()
        self.assertEqual(str(w.route['state']),"disabled")
        self.assertTrue(w.route.tag_ranges("route-target"))
        w.attach_editor()
        w.pause.set(); w.pause_ready=True; w.edit_remaining()
        self.assertEqual(str(w.route['state']),"normal")
        self.assertTrue(w.route_map.locked is False)
        self.assertEqual(w.route_map.protected,1)
        w.apply_map_route([points[0],(24.003,120.),points[2]])
        w.cancel_remaining()
        self.assertEqual(w.map_points(),points)
        self.assertEqual(str(w.route['state']),"disabled")

    def test_apply_remaining_and_keep_new_full_route(self):
        w=self.window
        points=[(24.,120.),(24.001,120.)]
        w.set_route_points(points)
        w.action="play"; w.running_points=points
        w.progress=dict(point=(24.0005,120.),completed=1,target=1,total=2,remaining=10)
        w.pause.set(); w.pause_ready=True
        w.session=RouteSession(points,"walk",18,10,w.stop,w.pause,lambda *a:None)
        w.edit_remaining()
        updated=[points[0],(24.002,120.001)]
        w.apply_map_route(updated)
        w.apply_remaining()
        self.assertEqual(w.session.commands.get_nowait(),updated)
        self.assertFalse(w.pause.is_set())
        self.assertEqual(w.map_points(),updated)

    def test_jump_worker_updates_text_colors_through_real_queue(self):
        w=self.window
        w.set_route_points([(24.,120.),(24.001,120.),(24.002,120.)])
        w.route_mode.set('jump')
        w.dwell_seconds.set('1')
        errors=[]
        self.root.report_callback_exception=lambda *args:errors.append(args)
        async def fake_phone(*args,**kwargs):
            await kwargs['session'].run(Location(),app.route_segments,app.interpolate)
            return 'test complete'
        observed=set()
        with patch.object(app,'run_on_phone',fake_phone):
            w.start('play')
            deadline=time.monotonic()+6
            while w.action and time.monotonic()<deadline:
                self.root.update()
                if w.progress:
                    completed=w.progress['completed']
                    target=w.progress['target']
                    observed.add(completed)
                    for line in range(1,completed+1):
                        self.assertIn('route-completed',w.route.tag_names(f'{line}.0'))
                    if target<3:
                        self.assertIn('route-target',w.route.tag_names(f'{target+1}.0'))
                time.sleep(.01)
        self.assertIsNone(w.action)
        self.assertFalse(errors)
        self.assertTrue({0,1,2,3}.issubset(observed),observed)


if __name__ == '__main__':
    unittest.main()
