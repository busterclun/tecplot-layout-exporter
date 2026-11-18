"""Shared validation and Windows output naming rules."""
import math
import os
import re
from dataclasses import dataclass
from pathlib import Path


REGIONS = {
    "Current Frame": ("CurrentFrame", "仅导出当前活动绘图框"),
    "All Frames": ("AllFrames", "导出所有绘图框所占的最小矩形"),
    "Work Area": ("WorkArea", "导出整个工作区域"),
}


class Cancelled(Exception):
    pass


def check_times(times):
    if not times or any(not math.isfinite(t) for t in times):
        raise ValueError("没有有效的瞬态 Solution Times。请确认活动绘图框已有瞬态数据及活动 Strand。")
    if any(a >= b for a, b in zip(times, times[1:])):
        raise ValueError("时间序列并非严格递增，无法可靠地按时间步编号导出。")
    return times


def valid_prefix(value):
    if (not value.strip() or re.search(r'[<>:"/\\|?*\x00-\x1f]', value)
            or value.endswith((" ", ".")) or os.path.isreserved(value)):
        raise ValueError(f"无效的 Windows 文件名前缀「{value}」。")


@dataclass
class Options:
    output: str
    video: bool = True
    images: bool = True
    video_prefix: str = "VOF_Animation"
    png_prefix: str = "VOF"
    video_width: int = 2400
    png_width: int = 2400
    fps: int = 15
    video_ss: int = 2
    png_ss: int = 2
    region: str = "Current Frame"
    start: float | None = None
    end: float | None = None
    step: int = 1
    video_dir: str | None = None
    png_dir: str | None = None
    parallel: bool = False

    def destinations(self):
        return {kind: self.target(kind).parent
                for kind, enabled in (("MP4", self.video), ("PNG", self.images)) if enabled}

    def selection(self, times):
        check_times(times)
        if not self.video and not self.images:
            raise ValueError("请至少启用一种导出格式。")
        if self.region not in REGIONS or self.step < 1:
            raise ValueError("请选择有效的 Region 和正整数时间步间隔。")
        for kind, directory in self.destinations().items():
            if not directory.is_absolute():
                raise ValueError(f"请为 {kind} 选择绝对路径作为保存目录。")
        for enabled, prefix, width, ss in (
            (self.video, self.video_prefix, self.video_width, self.video_ss),
            (self.images, self.png_prefix, self.png_width, self.png_ss),
        ):
            if enabled:
                valid_prefix(prefix)
                if width < 1 or not 1 <= ss <= 16:
                    raise ValueError("宽度须为正整数，Supersample 须在 1～16 之间。")
        if self.video and (self.fps < 1 or self.video_width % 2):
            raise ValueError("MP4 默认 H.264 编码需要偶数宽度，FPS 须为正整数。")
        lo = times[0] if self.start is None else self.start
        hi = times[-1] if self.end is None else self.end
        if not times[0] <= lo <= hi <= times[-1]:
            raise ValueError(f"时间范围须位于 {times[0]} ～ {times[-1]} 内，且起点不能晚于终点。")
        indices = [i for i, t in enumerate(times) if lo <= t <= hi][::self.step]
        if not indices:
            raise ValueError("所选区间没有已保存的 Solution Time。")
        return indices

    def target(self, kind, index=1):
        root = Path(self.output)
        if kind == "MP4":
            folder = root / "Animation" if self.video_dir is None else Path(self.video_dir)
            return folder / (self.video_prefix + ".mp4")
        folder = root / "PNG_Sequence" if self.png_dir is None else Path(self.png_dir)
        return folder / f"{self.png_prefix}_{index:06d}.png"

    def conflicts(self):
        found = []
        if self.video and self.target("MP4").exists():
            found.append(self.target("MP4"))
        folder = self.target("PNG").parent
        if self.images and folder.is_dir():
            pattern = re.compile(re.escape(self.png_prefix) + r"_[0-9]{6,}\.png", re.I)
            found.extend(p for p in folder.iterdir() if pattern.fullmatch(p.name))
        return found
