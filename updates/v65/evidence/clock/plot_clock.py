"""Plot measured virtual-playback cadence and maximum write interval."""
import argparse
import csv
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.ticker import NullFormatter


def plot(data, image):
    versions = (
        ('base', 'V6.3 stable', '#a84a34', 'o'),
        ('candidate', 'V6.4 candidate', '#125f73', 's'),
    )
    with data.open() as stream:
        rows = [r for r in csv.DictReader(stream) if r['target']=='24' and r['scenario']=='fixed']
    fig, (fps, gap) = plt.subplots(1, 2, figsize=(10.8, 4.7), layout='constrained')
    fig.suptitle('Terminal Cinema playback under sparse audio-clock updates',
                 fontsize=16, fontweight='bold')
    for version, label, color, marker in versions:
        records = [r for r in rows if r['version']==version]
        cadence = [int(r['cadence_ms']) for r in records]
        fps.plot(cadence, [int(r['writes'])/8 for r in records],
                 label=label, lw=2.4, marker=marker, color=color, alpha=.90)
        gap.plot(cadence, [float(r['interval_max_ms']) for r in records],
                 label=label, lw=2.4, marker=marker, color=color, alpha=.90)
    fps.axhline(24, color='#686e72', lw=1, ls=':', alpha=.7)
    fps.set(ylabel='Completed writes per second', ylim=(0, 26))
    gap.axhline(1000/24, color='#686e72', lw=1, ls=':', alpha=.7)
    gap.set(ylabel='Longest gap between writes (ms)', yscale='log')
    gap.set_yticks([40, 80, 160, 320, 640, 1000], labels=['40','80','160','320','640','1000'])
    gap.yaxis.set_minor_formatter(NullFormatter())
    for ax in (fps, gap):
        ax.set_xscale('log')
        ticks = [10, 25, 50, 100, 250, 500, 1000]
        ax.set_xticks(ticks, labels=[str(t) for t in ticks])
        ax.xaxis.set_minor_formatter(NullFormatter())
        ax.set_xlabel('Audio position update interval (ms)')
        ax.grid(axis='y', alpha=.2)
        ax.spines[['top','right']].set_visible(False)
    fps.legend(loc='lower left',frameon=False)
    fig.supxlabel('24 FPS target, 8 seconds of virtual playback per run, immediate sink',
                  fontsize=10, color='#3c4448')
    fig.savefig(image, dpi=160)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('clock_matrix',type=Path)
    parser.add_argument('image',type=Path)
    args = parser.parse_args()
    plot(args.clock_matrix, args.image)
