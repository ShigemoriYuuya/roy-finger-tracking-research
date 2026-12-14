"""PINKY_WIP: numeric examples for DESIGN.md, not a runtime implementation."""
import math
import unittest

from analyze import inv, mul, unit


def axial(opened, current, axis):
    """Signed twist in the local open frame. Return None for a degenerate twist."""
    q = mul(inv(unit(opened)), unit(current))
    if q[0] < 0:
        q = tuple(-x for x in q)
    v = sum(x*y for x, y in zip(q[1:], axis))
    if math.hypot(v, q[0]) < 1e-6:
        return None
    return 2*math.atan2(v, q[0])


def estimate(angles, spans, weights):
    denominator = sum(w*c*c for w,c in zip(weights,spans))
    if denominator < 1e-8:
        return None
    value = sum(w*c*t for w,c,t in zip(weights,spans,angles)) / denominator
    return min(1,max(0,value)) if math.isfinite(value) else None


def response(t, latched=False, *, lo=.08, hi=.10, gamma=1., snap=False, release=.68,
             engage=.88, amount=0., ring=0., dt=1/90):
    values = t, lo, hi, gamma, release, engage, amount, ring, dt
    if not all(map(math.isfinite, values)) or not (
            0 <= lo <= .45 and 0 <= hi <= .45 and lo+hi <= .8 and .5 <= gamma <= 2 and
            0 <= release < engage <= 1 and engage-release >= .05-1e-8 and 0 < dt <= .1 and
            0 <= amount <= 1 and 0 <= ring <= 1):
        return None, False
    x = min(1,max(0,(t-lo)/(1-lo-hi))) ** gamma
    y = x*(1-amount)+amount*ring
    hold = snap and (y > release if latched else y >= engage)
    return (1 if hold else y), hold


def rotation(a, axis):
    return (math.cos(a/2), *(x*math.sin(a/2) for x in axis))


class Model(unittest.TestCase):
    def test_negative_control(self):
        x,y,z = (1,0,0),(0,1,0),(0,0,1)
        o = rotation(.3, z)
        for tilt in (-.65,0,.4):
            for bend in (-.25,0,.25,.8):
                q = mul(o, mul(rotation(tilt,y),rotation(bend,x)))
                t = axial(o,q,x)
                self.assertAlmostEqual(t,bend)
                self.assertAlmostEqual(axial(o,[-v for v in q],x),bend)
                self.assertAlmostEqual(estimate([t],[.5],[1]),min(1,max(0,2*bend)))
        self.assertIsNone(axial(o, mul(o, rotation(math.pi,y)), x))

    def test_weighted_span(self):
        self.assertIsNone(estimate([.5],[0],[1]))
        self.assertAlmostEqual(estimate([.8,.2,.15],[.1,.4,.3],[0,1,1]),.5)
        self.assertAlmostEqual(estimate([.4,.3],[.4,.3],[1,1]),1)

    def test_endpoints_and_curve(self):
        for g in (.5, 1, 2):
            values = [response(i/100,gamma=g)[0] for i in range(101)]
            self.assertEqual(sorted(values), values)
            self.assertEqual(values[8],0)
            self.assertEqual(values[90],1)
            self.assertAlmostEqual(values[49],.5**g)

    def test_hysteresis(self):
        state = False
        for t, expected in ((.87,False),(.88,True),(.76,True),(.681,True),(.68,False)):
            value,state = response(t,state,lo=0,hi=0,snap=True)
            self.assertEqual(state, expected)
            self.assertEqual(value,1 if expected else t)
        self.assertFalse(response(.75,True,snap=False)[1])

    def test_bad_settings_and_time(self):
        for bad in (math.nan,math.inf,-math.inf,-1,1e30):
            for name in ("dt","gamma","hi","lo","engage","release","amount"):
                self.assertEqual(response(.6,True,**{name:bad}),(None,False))
        for kwargs in (dict(dt=0),dict(lo=.45,hi=.4),dict(release=.8,engage=.8)):
            self.assertEqual(response(.4,True,**kwargs),(None,False))
        self.assertEqual(response(math.nan,True),(None,False))

    def test_follow(self):
        for a,expected in ((0,.2),(.5,.55),(1,.9)):
            self.assertAlmostEqual(response(.2,lo=0,hi=0,amount=a,ring=.9)[0],expected)


if __name__ == "__main__":
    unittest.main()
