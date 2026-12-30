from tg_contracts import OverlayClock
from tg_runtime import Stopwatch


def test_a_stopwatch_leaves_out_the_pauses():
    now = 100.0
    watch = Stopwatch(lambda: now)
    now = 103
    watch.resume()  # runs already
    assert watch.clock() == OverlayClock(time=3, running=True)
    watch.pause()
    now = 110
    watch.pause()
    assert watch.clock() == OverlayClock(time=3, running=False)
    watch.resume()
    now = 111
    assert watch.time == 4
