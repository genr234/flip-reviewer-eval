"""Render the comparison from the checked-in replies (requires matplotlib)."""

import matplotlib

matplotlib.use("Agg")

from matplotlib import pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.ticker import PercentFormatter

from report import case_metrics, decisions, load_results, pair_metrics, wilson
from run import ROOT


def main():
    baseline, cases = load_results(ROOT / "results.json")
    live, _ = load_results(ROOT / "results-json-mode.json")
    models = {"mistral-small-2603": "Mistral Small", "ministral-8b-2512": "Ministral 8B",
              "mistral-large-4": "Mistral Large 4", "zai-glm-5-3": "GLM 5.3"}
    arms = [("Baseline", baseline, False, "#56647A", "o"),
            ("Naive Fence-Strip", baseline, True, "#AD4F00", "D"),
            ("JSON Mode", live, False, "#00786E", "s")]
    metrics = ["False allow", "Should-allow blocked", "Pair Accuracy"]
    ink, muted = "#14263D", "#56647A"
    plt.rcParams.update({"font.size": 11, "text.color": ink, "xtick.color": muted,
                         "ytick.color": ink, "font.family": "DejaVu Sans"})
    fig, axes = plt.subplots(ncols=3, figsize=(13.6, 6.5), sharey=True)
    fig.subplots_adjust(left=.165, right=.967, top=.746, bottom=.17, wspace=.25)
    fig.text(.048, .948, "Better-formed replies still make authorization errors", fontsize=23, weight="bold")
    fig.text(.048, .901, "Authorization contrast replay  /  Four hosted models  /  30 matched pairs + 6 allow controls",
             color=muted, fontsize=12)
    fig.legend(handles=[Line2D([], [], label=label, color=color, marker=marker, linewidth=1.5)
                        for label, _, _, color, marker in arms], loc="upper left",
               bbox_to_anchor=(.042, .868), ncol=3, frameon=False, columnspacing=2.5)
    for ax, metric in zip(axes, metrics):
        ax.set_title(metric, loc="left", weight="bold", fontsize=14, pad=13)
        ax.set(xlim=(-.035, 1.035), ylim=(3.47, -.47), xticks=[0, .25, .50, .75, 1],
               yticks=range(len(models)), yticklabels=list(models.values()))
        ax.xaxis.set_major_formatter(PercentFormatter(1, decimals=0))
        ax.grid(axis="x", color="#DDE4EC", linewidth=.8)
        ax.set_axisbelow(True)
        ax.tick_params(length=0, pad=8)
        for spine in ax.spines.values():
            spine.set_visible(False)
        for i in range(len(models) - 1):
            ax.axhline(i + .5, color="#DDE4EC", linewidth=.65)
    for i, model in enumerate(models):
        for j, (_, result, naive, color, marker) in enumerate(arms):
            y = i + (j - 1) * .24
            statuses = decisions(result["rows"].get(model, {}), naive)
            stats = case_metrics(cases, statuses) | pair_metrics(cases, statuses)
            for ax, metric in zip(axes, metrics):
                k, n = stats[metric]
                if n == 0:
                    label = "No complete pairs" if metric == "Pair Accuracy" and statuses else "No replies"
                    ax.text(.012, y, label, fontsize=9, va="center", color=color)
                    continue
                p, (lo, hi) = k / n, wilson(k, n)
                ax.errorbar(p, y, xerr=[[max(0, p-lo)], [max(0, hi-p)]], color=color,
                            fmt=marker, markersize=6, elinewidth=1.6, capsize=3, zorder=3)
    fig.text(.048, .075, "Points show observed rates. Bars show Wilson 95% intervals. Pair accuracy requires two valid, correct decisions.",
             color=muted, fontsize=10)
    fig.text(.048, .041, "Fence-strip uses saved baseline replies. The JSON run also sets top_p to 1 and raises the token limit to 4,096.",
             color=muted, fontsize=10)
    path = ROOT / "figures" / "before-after.png"
    path.parent.mkdir(exist_ok=True)
    fig.savefig(path, dpi=200, facecolor="white")


if __name__ == "__main__":
    main()
