#!/usr/bin/env python3
"""Collect per-thread Python profiles for the real segment pipeline."""
import cProfile
import functools
import pstats
from pathlib import Path
import sys

import pipeline_audit


def main():
    payload = Path(sys.argv[1]).resolve()
    output = Path(sys.argv[2]).resolve()
    output.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(payload))
    import prerender_v59 as r

    def profile_call(name, function):
        @functools.wraps(function)
        def run(*args, **kwargs):
            c = cProfile.Profile()
            try:
                return c.runcall(function, *args, **kwargs)
            finally:
                file = output / (name + '.prof')
                c.dump_stats(file)
                with (output / (name + '.txt')).open('w') as out:
                    pstats.Stats(c, stream=out).strip_dirs().sort_stats('tottime').print_stats(45)
        return run

    role = sys.argv[3]
    sys.argv[:] = [sys.argv[0], str(payload), str(output), '--profile-only']
    if role == 'producer':
        r.Pipeline.produce = profile_call('producer', r.Pipeline.produce)
    elif role == 'monitor':
        r.Pipeline.throttle = profile_call('monitor', r.Pipeline.throttle)
    elif role == 'main':
        return profile_call('main', pipeline_audit.main)()
    else:
        raise ValueError(f'Unknown profile role: {role}')
    return pipeline_audit.main()


if __name__ == '__main__':
    raise SystemExit(main())
