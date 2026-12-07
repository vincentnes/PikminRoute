"""Generate a local, straight-line lawnmower route inside a simple polygon."""
import math
import heapq


def cross(a, b, c):
    return (b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0])


def inside(point, polygon):
    x, y = point
    found = False
    for a, b in zip(polygon, polygon[1:] + polygon[:1]):
        if abs(cross(a, b, point)) < 1e-6 and min(a[0], b[0])-1e-7 <= x <= max(a[0], b[0])+1e-7 and min(a[1], b[1])-1e-7 <= y <= max(a[1], b[1])+1e-7:
            return True
        if (a[1] > y) != (b[1] > y) and x < a[0]+(y-a[1])*(b[0]-a[0])/(b[1]-a[1]):
            found = not found
    return found


def visible(a, b, polygon):
    # Subdivide at every boundary intersection; every open subsegment must be inside.
    ts = [0., 1.]
    dx, dy = b[0]-a[0], b[1]-a[1]
    for c, d in zip(polygon, polygon[1:] + polygon[:1]):
        ex, ey = d[0]-c[0], d[1]-c[1]
        det = dx*ey-dy*ex
        if abs(det) > 1e-9:
            t = ((c[0]-a[0])*ey-(c[1]-a[1])*ex)/det
            u = ((c[0]-a[0])*dy-(c[1]-a[1])*dx)/det
            if 0 < t < 1 and -1e-8 <= u <= 1+1e-8:
                ts.append(t)
    ts.sort()
    return all(inside((a[0]+dx*(s+t)/2, a[1]+dy*(s+t)/2), polygon) for s, t in zip(ts, ts[1:]))


def connector(a, b, polygon):
    if visible(a, b, polygon):
        return [b]
    nodes = [a, b] + polygon
    distances = [float('inf')]*len(nodes)
    distances[0] = 0
    previous = {}
    pending = [(0., 0)]
    while pending:
        distance, i = heapq.heappop(pending)
        if distance != distances[i]:
            continue
        if i == 1:
            path = [b]
            while i != 0:
                i = previous[i]
                if i:
                    path.append(nodes[i])
            return path[::-1]
        for j, point in enumerate(nodes):
            candidate = distance + math.dist(nodes[i], point)
            if candidate < distances[j] and visible(nodes[i], point, polygon):
                distances[j] = candidate
                previous[j] = i
                heapq.heappush(pending, (candidate, j))
    raise ValueError("範圍無法連接，請重新圈選。")


def generate_sweep(vertices, spacing=30, direction="north_south"):
    if not math.isfinite(spacing) or not 1 <= spacing <= 1000:
        raise ValueError("掃描間距請設定為 1～1000 公尺。")
    if not 3 <= len(vertices) <= 60:
        raise ValueError("請圈選 3～60 個角點。")
    if direction not in ("north_south", "east_west"):
        raise ValueError("掃描方向無效。")
    if any(not (-85 <= lat <= 85 and -180 <= lon <= 180) for lat, lon in vertices):
        raise ValueError("掃區座標超出支援範圍。")
    lat0, lon0 = vertices[0]
    mx, my = 111195 * math.cos(math.radians(lat0)), 111195
    polygon = [(((lon-lon0+180)%360-180)*mx, (lat-lat0)*my) for lat, lon in vertices]
    if direction == "north_south":
        polygon = [(y, x) for x, y in polygon]
    if max(math.dist(a, b) for a in polygon for b in polygon) > 50000:
        raise ValueError("一次請圈選 50 公里以內的區域。")
    edges = list(zip(polygon, polygon[1:]+polygon[:1]))
    for i, (a, b) in enumerate(edges):
        if math.dist(a, b) < .01:
            raise ValueError("範圍角點不可重複。")
        for j, (c, d) in enumerate(edges):
            if j <= i or j == i+1 or (i == 0 and j == len(edges)-1):
                continue
            if cross(a,b,c)*cross(a,b,d) <= 0 and cross(c,d,a)*cross(c,d,b) <= 0 and max(min(a[0],b[0]),min(c[0],d[0])) <= min(max(a[0],b[0]),max(c[0],d[0])) and max(min(a[1],b[1]),min(c[1],d[1])) <= min(max(a[1],b[1]),max(c[1],d[1])):
                raise ValueError("圈選邊界不可交叉，請重新圈選。")
    area = abs(sum(a[0]*b[1]-b[0]*a[1] for a,b in edges))/2
    if area < 1:
        raise ValueError("圈選範圍太小，或角點位於同一直線。")
    ymin, ymax = min(y for x,y in polygon), max(y for x,y in polygon)
    rows = max(1, math.ceil((ymax-ymin)/spacing))
    if rows > 2500:
        raise ValueError("路線過密，請加大間距或縮小區域。")
    path = []
    for row in range(rows):
        y = ymin+(row+.5)*(ymax-ymin)/rows
        xs = sorted(a[0]+(y-a[1])*(b[0]-a[0])/(b[1]-a[1]) for a,b in edges if (a[1]>y)!=(b[1]>y))
        intervals = [(xs[i],xs[i+1]) for i in range(0,len(xs)-1,2) if xs[i+1]-xs[i] > .001]
        if row % 2:
            intervals = [(b,a) for a,b in intervals[::-1]]
        for x1,x2 in intervals:
            start, end = (x1,y),(x2,y)
            path.extend(connector(path[-1],start,polygon) if path else [start])
            path.append(end)
            if len(path) > 10000:
                raise ValueError("路標過多，請加大間距或縮小區域。")
    if direction == "north_south":
        path = [(y,x) for x,y in path]
    return [(round(lat0+y/my, 7), round((lon0+x/mx+180)%360-180, 7)) for x,y in path]
