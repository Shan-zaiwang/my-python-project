"""Generate and flatten a curled page using synthetic coordinates only."""
import argparse
from pathlib import Path
import numpy as np

from surfaces import write_surface
from unwrap import unwrap


def curl(h=74,w=112):
    row,col = np.mgrid[:h,:w].astype(float)
    # The cylinder is intrinsically flat. Vary the input drawing speed and
    # apply a shear so that lifting a uniform grid gives nonuniform distances.
    r = 120.
    arc = 2*col + 7*np.sin(col/12.) + .45*row
    height = 2*row + 2*np.sin(col/20.)
    xyz = np.stack((200+r*np.cos(arc/r),180+r*np.sin(arc/r),32+height),axis=2)
    missing = ((col-.58*w)/(.08*w))**2+((row-.35*h)/(.12*h))**2 < 1
    xyz[missing] = -1.
    return xyz.astype(np.float32)


def example(folder):
    folder = Path(folder)
    folder.mkdir(exist_ok=False,parents=True)
    xyz = curl()
    write_surface(folder/'page',xyz,2.,'synthetic-curl')
    report = unwrap(folder/'page',folder/'flat',pitch=2.,obj=True)
    print('Synthetic surface with a hole')
    for key in ('before','after','resampled'):
        row = report[key]
        print(f"{key:12s} E={row['energy']:.8g}   within 5%={row['within_5pct']:.1%}")
    print(folder/'flat'/'report.json')
    return report


if __name__=='__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('folder',nargs='?',type=Path,default=Path('demo-output'))
    example(ap.parse_args().folder)
