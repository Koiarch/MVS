"""Generate the two local inference fixtures without game art or camera images."""
import sys
from pathlib import Path

import cv2
import numpy as np


def draw(talking):
    canvas = np.full((840, 1070, 3), (53, 36, 26), dtype=np.uint8)
    image = canvas[60:, 470:]
    skin, shadow = (154, 190, 236), (112, 140, 199)
    hair, ink = (54, 39, 35), (36, 24, 26)

    def oval(x, y, w, h, color, angle=0):
        cv2.ellipse(image, (x, y), (w, h), angle, 0, 360, color, -1, cv2.LINE_AA)

    def line(points, color, width):
        cv2.polylines(image, [np.array(points)], False, color, width, cv2.LINE_AA)

    oval(300, 290, 266, 266, (83, 59, 39))
    for d in (-1, 1):
        line([(300+d*130, 357), (300+d*214, 571), (300+d*79, 705)], skin, 65)
        line([(300+d*135, 356), (300+d*185, 478)], (142, 121, 51), 89)
        oval(300+d*86, 705, 48, 38, skin)
    oval(300, 538, 167, 253, (166, 155, 64))
    oval(300, 321, 78, 46, hair)
    line([(300, 245), (300, 312)], shadow, 105)
    oval(300, 309, 54, 36, shadow)
    oval(300, 149, 115, 135, hair)
    for x in (201, 399):
        oval(x, 177, 21, 33, shadow)
    oval(300, 183 if talking else 167, 99, 141 if talking else 125, skin)
    oval(260, 71, 78, 37, hair, -28)
    oval(364, 76, 59, 31, hair, 44)
    for d in (-1, 1):
        x = 300 + 42*d
        line([(x-29, 139), (x-7, 131), (x+21, 135)], hair, 7)
        oval(x, 165, 26, 15, shadow)
        oval(x, 163, 25, 13, (234, 244, 255))
        oval(x, 163, 12, 13, hair)
        oval(x, 163, 7, 9, ink)
        oval(x-5, 158, 3, 3, (255, 255, 255))
        cv2.ellipse(image, (x, 165), (26, 15), 0, 184, 355, ink, 3, cv2.LINE_AA)
    line([(298, 173), (287, 204), (301, 208), (312, 204)], shadow, 4)
    line([(288, 205), (294, 206)], hair, 2)
    line([(306, 206), (312, 205)], hair, 2)
    if talking:
        oval(300, 257, 42, 40, (91, 76, 183))
        oval(300, 256, 38, 35, ink)
        oval(300, 229, 26, 6, (231, 245, 252))
        oval(300, 280, 23, 9, (118, 112, 217))
    else:
        oval(300, 236, 32, 7, (116, 120, 209))
        line([(267, 232), (286, 236), (313, 236), (333, 232)], hair, 3)
    return canvas


if __name__ == '__main__':
    target = Path(sys.argv[1])
    target.mkdir(parents=True, exist_ok=True)
    for name, talking in [('Studio.png', False), ('Speech.png', True)]:
        if not cv2.imwrite(str(target / name), draw(talking)):
            raise OSError(name)
