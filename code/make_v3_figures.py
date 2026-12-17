import csv, collections, statistics
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
plt.rcParams.update({'font.size':8,'font.family':'serif'})
base='.'
rows=list(csv.DictReader(open('.')))
# backlog over time mean per cap/rate sustained
fig,ax=plt.subplots(figsize=(3.4,2.4))
for cap,rate,style in [('250m','2000','-'),('100m','1000','--'),('100m','2000','-'),('100m','3000',':')]:
    series=collections.defaultdict(list)
    for r in rows:
        if r['stage']=='sustained' and r['cap']==cap and r['rate_target']==rate:
            t=float(r['t_gen_s'])
            if 0<=t<=185: series[round(t)].append(float(r['backlog'])/1000)
    xs=sorted(series); ys=[statistics.mean(series[x]) for x in xs]
    ax.plot(xs,ys,style,label=f"{cap}/{rate}")
ax.set_xlabel('Generator time (s)'); ax.set_ylabel('Backlog (k events)')
ax.legend(frameon=False,fontsize=7,ncol=2); ax.spines[['top','right']].set_visible(False)
fig.tight_layout(); fig.savefig(base+'fig-backlog.pdf'); fig.savefig(base+'fig-backlog.png',dpi=300); plt.close(fig)
# sustained vs burst
fig,ax=plt.subplots(figsize=(3.4,2.4))
labels=['250m\nburst','100m\nburst','250m/2000\nsust.','100m/1000\nsust.','100m/2000\nsust.']
dead=[75.3,29.6,73.2,63.7,26.8]; quie=[98.8,97.2,78.6,75.5,32.7]
x=range(len(labels)); w=0.38
ax.bar([i-w/2 for i in x],dead,w,label='Deadline',color='#999999')
ax.bar([i+w/2 for i in x],quie,w,label='Quiescence',color='#222222')
for i,v in enumerate(quie): ax.text(i+w/2,v+2,f'{v:.1f}',ha='center',fontsize=7)
ax.set_xticks(list(x)); ax.set_xticklabels(labels,fontsize=6.5); ax.set_ylabel('Exec coverage (%)'); ax.set_ylim(0,112)
ax.legend(frameon=False,fontsize=7); ax.spines[['top','right']].set_visible(False)
fig.tight_layout(); fig.savefig(base+'fig-regimes.pdf'); fig.savefig(base+'fig-regimes.png',dpi=300); plt.close(fig)
# estimator error log scale
fig,ax=plt.subplots(figsize=(3.4,2.4))
labels=['Counter\nmetrics','Counter\nexport','Forecast\nLORO','Forecast\nLOCO','Naive\nmetrics','Naive\nexport']
vals=[0.01,0.02,2.81,3.30,32.69,65.63]
ax.bar(range(len(vals)),vals,color=['#222222','#444444','#777777','#999999','#bbbbbb','#dddddd'],edgecolor='black',linewidth=0.5)
ax.set_yscale('log'); ax.set_ylabel('MAE (pp, log scale)'); ax.set_xticks(range(len(vals))); ax.set_xticklabels(labels,fontsize=6.5)
for i,v in enumerate(vals): ax.text(i,v*1.25,f'{v:g}',ha='center',fontsize=7)
ax.spines[['top','right']].set_visible(False)
fig.tight_layout(); fig.savefig(base+'fig-estimator.pdf'); fig.savefig(base+'fig-estimator.png',dpi=300); plt.close(fig)
# admission matrix corrected annotation
import numpy as np
data=np.array([[100,100,0,100,100,100],[0,0,0,0,0,100],[100,0,0,0,0,0],[100,0,0,0,100,100],[100,0,0,0,0,100]])
desired=np.array([[1,0,1,0,0,0],[0,1,1,1,1,0],[1,1,1,1,1,1],[1,1,1,1,0,0],[1,1,1,1,1,0]],bool)
fig,ax=plt.subplots(figsize=(3.4,2.6))
for i in range(5):
 for j in range(6):
  ax.add_patch(plt.Rectangle((j,i),1,1,facecolor='#cfe3cf' if desired[i,j] else '#e8c4c4',edgecolor='white',hatch=None if desired[i,j] else 'xx'))
  ax.text(j+.5,i+.5,str(data[i,j]),ha='center',va='center',fontsize=8)
ax.set_xlim(0,6); ax.set_ylim(5,0); ax.set_xticks([i+.5 for i in range(6)]); ax.set_xticklabels(['Legit','Attacker','Spoof','S3','S3b*','HostNet$^\\dagger$'],fontsize=7)
ax.set_yticks([i+.5 for i in range(5)]); ax.set_yticklabels(['P0 none','P1a ipBlock','P1b iptables','P2 identity','P3 +admission'],fontsize=7)
ax.tick_params(length=0)
for s in ax.spines.values(): s.set_visible(False)
fig.tight_layout(); fig.savefig(base+'fig-admission-matrix.pdf'); fig.savefig(base+'fig-admission-matrix.png',dpi=300)
print('done')
