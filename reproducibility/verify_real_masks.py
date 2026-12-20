"""Recheck archived 30 m real-scene masks, not source reflectance imagery."""
from pathlib import Path
from PIL import Image
import numpy as np
p=Path(__file__).parent/'real_masks'
v1,v2,g=(np.array(Image.open(p/n)) for n in ['valid_1.tif','valid_2.tif','RemainingGaps.tif'])
assert v1.shape==v2.shape==g.shape
assert np.isin(v1,[0,1]).all() and np.isin(v2,[0,1]).all() and np.isin(g,[0,1,255]).all()
inside=g!=255
a=(v1==1)&inside;b=(v2==1)&inside
counts=[int(inside.sum()),int((a&b).sum()),int((a&~b).sum()),int((~a&b).sum()),int(((~(a|b))&inside).sum()),int(np.count_nonzero((g==1)!=((~(a|b))&inside)))]
assert counts==[200177,200146,19,12,0,0]
print(dict(zip(['AOI_cells','both','only1','only2','remaining','mismatches'],counts)))
