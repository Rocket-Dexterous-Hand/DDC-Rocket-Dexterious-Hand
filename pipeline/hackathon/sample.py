"""Sample this hall's two desk banks. Dimensions and positions use scene metres."""
import json
import math
from pathlib import Path
import random

CATALOG = json.loads(Path(__file__).with_name('catalog.json').read_text())
DESK_WIDTH, DESK_DEPTH, DESK_HEIGHT = 1.14, .66, .74
AISLE_WIDTH = 2.6
# Long desk edge is parallel to world Y. The aisle runs along X.
AISLE_Y = -2.04
ROW_X = (-3.70, -1.80, .10, 2.00)


def footprint(width, depth, yaw):
    c, s = abs(math.cos(yaw)), abs(math.sin(yaw))
    return (width*c + depth*s)/2, (width*s + depth*c)/2


def sample_items(rng, primary_side):
    # Coordinates local to the desk: u along its long edge, v across its depth.
    keys = ['laptop'] + rng.sample(list(CATALOG)[1:], rng.randint(2, 4))
    keys.sort(key=lambda k: CATALOG[k][2]*CATALOG[k][3], reverse=True)
    for _ in range(20):
        placed = pack_items(rng, primary_side, keys)
        if placed is not None:
            return placed
    raise ValueError('Unable to pack sampled items within this desk')


def pack_items(rng, primary_side, keys):
    placed, bounds = [], []
    for key in keys:
        width, depth = CATALOG[key][2:4]
        for _ in range(1000):
            yaw = (math.pi if primary_side < 0 else 0) + math.radians(rng.uniform(-12,12))
            if key != 'laptop':
                yaw += math.radians(rng.uniform(-35,35))
            hx, hy = footprint(width, depth, yaw)
            max_u, max_v = DESK_WIDTH/2-hx-.025, DESK_DEPTH/2-hy-.025
            u, v = rng.uniform(-max_u,max_u), rng.uniform(-max_v,max_v)
            if key == 'laptop':
                u *= .68
                v = rng.uniform(.018, max_v) * primary_side
            if any(abs(u-x)<hx+a+.018 and abs(v-y)<hy+b+.018 for x,y,a,b in bounds):
                continue
            placed.append(dict(key=key,u=u,v=v,yaw=yaw))
            bounds.append((u,v,hx,hy))
            break
        else:
            return None
    return placed


def sample(seed):
    rng = random.Random(seed)
    tables = []
    for bank, sign in [('left',-1), ('right',1)]:
        for row, x in enumerate(ROW_X,1):
            for col in range(5):
                y = AISLE_Y + sign*(AISLE_WIDTH/2 + DESK_WIDTH/2 + col*1.29)
                side = rng.choice([-1,1])
                seats = [(side,-.29),(-side,.04)]
                if rng.randrange(2):
                    seats.append((side,.29))
                else:
                    seats[0] = (side,-.04)
                chairs = []
                for facing_side, u in seats:
                    cx = x + facing_side*rng.uniform(.59,.62)
                    cy = y + u + rng.uniform(-.022,.022)
                    # Local +Y is the direction a seated person faces.
                    yaw = facing_side*math.pi/2 + math.radians(rng.uniform(-9,9))
                    chairs.append(dict(x=cx,y=cy,yaw=yaw))
                tables.append(dict(id=f'{bank}_{row}_{col+1}',bank=bank,row=row,column=col+1,
                                   x=x,y=y,chairs=chairs,items=sample_items(rng,side)))
    return tables
