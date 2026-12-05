"""String values accepted by the unified video endpoint."""

from enum import Enum


class Resolution(str, Enum):
    P480 = "480p"
    P720 = "720p"
    P1080 = "1080p"


class AspectRatio(str, Enum):
    R16_9 = "16:9"
    R9_16 = "9:16"
    R1_1 = "1:1"
    R4_3 = "4:3"
    R3_4 = "3:4"
    R21_9 = "21:9"
    ADAPTIVE = "adaptive"
