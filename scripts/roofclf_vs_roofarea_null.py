# roofclf against a roof-area-only price (same production machinery with p = 1), 2026-11-21.
# Leave-one-area-out on the pinned 19; writes results/roofclf_survey_sim/d_roofclf_vs_roofarea_null.csv.
import sys, logging; sys.path.insert(0,'scripts'); sys.path.insert(0,'src')
import numpy as np, pandas as pd
from scipy.stats import spearmanr
import roofclf_survey_sim as S
from earthpv import sub400_capacity as sc
logging.disable(logging.WARNING)
pinned = sc.PINNED_COVERAGE_QUADRATS['pakistan']
df, dens = S.calibration_table(S.Path('data/roofclf/buildings.geoparquet'), 'pakistan')
small = df[df.roof_area_m2 < 400]
y = small.has_pv.astype(bool).to_numpy(); pv = small.pv_area_true_m2.to_numpy(); a = small.roof_area_m2.to_numpy(); p = small.p_oof.to_numpy()
print('AUC roofs<400: roofclf', round(S.auc(y, p), 3), ' roof area alone', round(S.auc(y, a), 3))
# within-area AUC (ranking inside one place)
w = []
for q, g in small.groupby('quadrat'):
    yy = g.has_pv.astype(bool).to_numpy()
    if 10 <= yy.sum() < len(yy) - 10:
        w.append((S.auc(yy, g.p_oof.to_numpy()), S.auc(yy, g.roof_area_m2.to_numpy())))
w = np.array(w); print('median within-area AUC: roofclf', round(np.median(w[:, 0]), 3), ' roof area', round(np.median(w[:, 1]), 3), ' areas', len(w))
# concentration: share of PV area in the top x% of roofs
for frac in (0.05, 0.1, 0.2):
    k = int(frac * len(small))
    tp = pv[np.argsort(-p)[:k]].sum() / pv.sum(); ta = pv[np.argsort(-a)[:k]].sum() / pv.sum()
    print(f'top {int(frac*100)}% of roofs hold PV area: roofclf {tp:.2f}  roof area {ta:.2f}')
# LOQO pricing: production (roofclf) vs roof-area null through the same machinery (p = 1)
dnull = df.assign(p_oof=1.0)
rows = []
for q in sorted(small.quadrat.unique()):
    if np.isnan(dens.loc[q]): continue
    s = small[small.quadrat == q]; truth = s.pv_area_true_m2.sum()
    if truth <= 0: continue
    rows.append(dict(quadrat=q, density=dens.loc[q], area_km2=None, truth=truth,
                     roofclf=S.production_loqo(df, dens, pinned, q),
                     null=S.production_loqo(dnull, dens, pinned, q)))
r = pd.DataFrame(rows)
r['err_roofclf'] = r.roofclf / r.truth - 1; r['err_null'] = r.null / r.truth - 1
r['better'] = np.where(r.err_roofclf.abs() < r.err_null.abs(), 'roofclf', 'null')
pd.set_option('display.width', 200)
print(r[['quadrat', 'density', 'truth', 'err_roofclf', 'err_null', 'better']].sort_values('density').round(3).to_string(index=False))
for name, m in (('all', r.density > 0), ('dense >=1000', r.density >= 1000), ('sparse <1000', r.density < 1000)):
    x = r[m]
    print(f"{name}: n={len(x)} median |err| roofclf {x.err_roofclf.abs().median():.3f} null {x.err_null.abs().median():.3f}; "
          f"log-error sd roofclf {np.log(x.roofclf/x.truth).std():.2f} null {np.log(x.null/x.truth).std():.2f}; roofclf better in {(x.better=='roofclf').sum()}")
# across-area geography: PV per roof, estimated vs true
nr = small.groupby('quadrat').size()
r['n'] = r.quadrat.map(nr)
print('Spearman of PV per roof across areas: roofclf', round(spearmanr(r.roofclf / r.n, r.truth / r.n)[0], 3), ' null', round(spearmanr(r.null / r.n, r.truth / r.n)[0], 3))
r.to_csv('results/roofclf_survey_sim/d_roofclf_vs_roofarea_null.csv', index=False)
