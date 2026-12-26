"""Geometry for the straight and cubic SVG segments used by the layouts."""
import re


def edge_boxes(d, pad):
    """Iterate conservative bounds, using the convex hull of each cubic subdivision."""
    tokens = iter(re.findall(r'[A-Za-z]|[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][+-]?\d+)?', d))

    def bounds(*points):
        x, y = zip(*points)
        return min(x)-pad, min(y)-pad, max(x)+pad, max(y)+pad

    def mid(a, b):
        return (a[0]+b[0])/2, (a[1]+b[1])/2

    def split(a, b, c, end, depth):
        if depth == 0:
            yield bounds(a, b, c, end)
            return
        p, q, r = mid(a, b), mid(b, c), mid(c, end)
        left, right = mid(p, q), mid(q, r)
        center = mid(left, right)
        yield from split(a, p, left, center, depth-1)
        yield from split(center, right, r, end, depth-1)

    x = y = 0
    command = None
    for token in tokens:
        if token.isalpha():
            command = token
            if token.upper() == 'Z':
                yield bounds((x, y), origin)
                x, y = origin
                continue
            token = next(tokens)
        op = command.upper()
        if op not in ('M', 'L', 'V', 'H', 'C'):
            raise ValueError(f'unsupported edge command {command}')
        ox, oy = (x, y) if command.islower() else (0, 0)
        if op == 'V':
            dest = (x, oy + float(token))
        elif op == 'H':
            dest = (ox + float(token), y)
        else:
            dest = (ox + float(token), oy + float(next(tokens)))
        if op == 'C':
            ctl = (ox + float(next(tokens)), oy + float(next(tokens)))
            end = (ox + float(next(tokens)), oy + float(next(tokens)))
            yield from split((x, y), dest, ctl, end, 5)
            dest = end
        elif op == 'M':
            origin = dest
            command = 'l' if command == 'm' else 'L'
        else:
            yield bounds((x, y), dest)
        x, y = dest
