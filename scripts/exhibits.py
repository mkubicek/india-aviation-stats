"""Measure exhibit copy at render time and export the actual plotted series."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXHIBITS = {}


def fit_text(fig):
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    ax = fig.axes[0]
    title = next(
        (t for t in (ax._left_title, ax.title, ax._right_title) if t.get_text()), None
    )
    subtitles = [
        t
        for t in ax.texts
        if t.get_transform() == ax.transAxes
        and t.get_position()[0] == 0
        and t.get_position()[1] >= 1
    ]
    copy = ([title] if title else []) + subtitles + list(fig.texts)
    width, height = fig.bbox.width, fig.bbox.height
    for t in copy:
        anchor = t.get_transform().transform(t.get_position())[0]
        available = {
            "left": width - anchor,
            "right": anchor,
            "center": 2 * min(anchor, width - anchor),
        }[t.get_ha()] - 24

        def measure(line):
            return renderer.get_text_width_height_descent(
                line, t.get_fontproperties(), False
            )[0]

        words = t.get_text().split()
        while True:
            lines = []
            for word in words:
                if not lines or measure(lines[-1] + " " + word) > available:
                    lines.append(word)
                else:
                    lines[-1] += " " + word
            if len(lines) <= 3 and all(measure(line) <= available for line in lines):
                break
            if t.get_fontsize() <= 8:
                raise ValueError(
                    f"Cannot fit exhibit copy in three lines: {t.get_text()}"
                )
            t.set_fontsize(t.get_fontsize() - 0.5)
        t.set_text("\n".join(lines))
    if title and subtitles:
        pad = (
            max(t.get_window_extent(renderer).height for t in subtitles) * 72 / fig.dpi
            + 12
        )
        ax.set_title(
            title.get_text(),
            loc="left",
            pad=pad,
            fontproperties=title.get_fontproperties(),
            color=title.get_color(),
        )
    foot = [t for t in fig.texts if t.get_position()[1] < 0.1]
    if len(foot) == 2:
        foot[0].set_y((foot[1].get_window_extent(renderer).y1 + 4) / height)
    fig.canvas.draw()
    top = max((t.get_window_extent(renderer).y1 for t in copy), default=0)
    bottom = max((t.get_window_extent(renderer).y1 for t in foot), default=0)
    fig.subplots_adjust(
        top=fig.subplotpars.top - max(0, top - height + 18) / height,
        bottom=max(fig.subplotpars.bottom, (bottom + 48) / height),
    )
    fig.canvas.draw()
    for t in copy:
        box = t.get_window_extent(renderer)
        if box.x0 < 0 or box.x1 > width or box.y0 < 0 or box.y1 > height:
            raise ValueError(f"Exhibit copy exceeds canvas: {t.get_text()}")
    labels = []
    for item in copy:
        text = " ".join(item.get_text().split())
        if "Generated " in text and "Coverage: " in text:
            text = "Source coverage " + text.split("Coverage: ")[-1].replace(
                "..", " to "
            )
        labels.append(text.rstrip("."))
    return ". ".join(labels) + "."


def export(fig, path, table):
    alt = fit_text(fig)
    csv = path.parent / "tables" / (path.stem + ".csv")
    csv.parent.mkdir(parents=True, exist_ok=True)
    table.to_csv(csv, index=False, float_format="%.15g")
    EXHIBITS[path.stem] = {
        "alt": alt,
        "table": str(csv.relative_to(ROOT) if csv.is_relative_to(ROOT) else csv),
    }
